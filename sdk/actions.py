"""Role-separated clients for customer-configured Firebreak actions."""
import json
import re
import time

from .refunds import GatewayError, _Client, _identifier


class UncertainAction(GatewayError):
    """The gateway outcome is unclear. Reconcile using the original request ID."""


def _tool(value):
    if (not isinstance(value, str) or len(value) > 128
            or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*(?:\.[A-Za-z][A-Za-z0-9_-]*)*", value)):
        raise ValueError("Invalid tool name")
    return value


def _arguments(value):
    def check(item, depth):
        if isinstance(item, (dict, list)) and depth > 16:
            raise ValueError
        if isinstance(item, dict):
            if any(not isinstance(key, str) for key in item):
                raise ValueError
            for child in item.values():
                check(child, depth + 1)
        elif isinstance(item, list):
            for child in item:
                check(child, depth + 1)
        elif type(item) is int:
            if abs(item) > 2**53 - 1:
                raise ValueError
        elif item is not None and type(item) not in (str, bool):
            raise ValueError

    if not isinstance(value, dict):
        raise ValueError("Expected JSON object arguments")
    try:
        check(value, 1)
        json.dumps(value, allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        raise ValueError("Expected JSON object arguments") from None
    return value


def _positive(value):
    if type(value) is not int or not 0 < value <= 2**63 - 1:
        raise ValueError("Expected positive integer")
    return value


class ActionIssuerClient(_Client):
    """Trusted backend only. Independently approve the exact tool arguments."""

    def create_run(self, run_id, limits, *, parent_run_id=None):
        """Create an immutable run budget before issuing grants for the run."""
        effects = {"read", "private_read", "write", "external"}
        if (type(limits) is not dict or set(limits) != effects
                or any(type(value) is not int or not 0 <= value <= 1_000_000
                       for value in limits.values())):
            raise ValueError("Invalid run limits")
        body = {"run_id": _identifier(run_id), "limits": dict(limits)}
        if parent_run_id is not None:
            body["parent_run_id"] = _identifier(parent_run_id)
            if body["parent_run_id"] == body["run_id"]:
                raise ValueError("Run cannot be its own parent")
        result = self._post("/v1/action-runs", body)
        returned = result.get("limits")
        if (set(result) != set(body) or type(result.get("run_id")) is not str
                or result["run_id"] != body["run_id"]
                or ("parent_run_id" in body and
                    (type(result.get("parent_run_id")) is not str
                     or result["parent_run_id"] != body["parent_run_id"]))
                or type(returned) is not dict
                or set(returned) != effects
                or any(type(returned[key]) is not int or returned[key] != body["limits"][key]
                       for key in effects)):
            raise GatewayError("Invalid run budget response")
        return body

    def issue(self, *, grant_id, agent, run_id, tool, arguments, expires_at, max_calls, units_per_call=1, intent_id=None, effect_units=None):
        if type(max_calls) is not int or not 1 <= max_calls <= 1000:
            raise ValueError("Invalid max_calls")
        if type(units_per_call) is not int or not 1 <= units_per_call <= 1_000_000:
            raise ValueError("Invalid units_per_call")
        now = int(time.time())
        if type(expires_at) is not int or not now < expires_at <= now + 86400:
            raise ValueError("Invalid expiry")
        body = dict(grant_id=_identifier(grant_id), agent=_identifier(agent),
                    run_id=_identifier(run_id), tool=_tool(tool), arguments=_arguments(arguments),
                    expires_at=_positive(expires_at), max_calls=_positive(max_calls))
        if intent_id is not None:
            body["intent_id"] = _identifier(intent_id)
            if max_calls != 1:
                raise ValueError("Intent grants require max_calls=1")
        if effect_units is not None:
            effects = {"read", "private_read", "write", "external"}
            if (type(effect_units) is not dict or not 2 <= len(effect_units) <= 4
                    or not set(effect_units) <= effects
                    or not ({"write", "external"} & set(effect_units))
                    or any(type(n) is not int or not 1 <= n <= 1_000_000 for n in effect_units.values())):
                raise ValueError("Invalid effect_units")
            primary = "external" if "external" in effect_units else "write"
            if intent_id is None or max_calls != 1 or units_per_call != effect_units[primary]:
                raise ValueError("Compound grants require an intent and matching primary units")
            body["effect_units"] = dict(effect_units)
        if units_per_call != 1:
            body["units_per_call"] = units_per_call
        result = self._post("/v1/action-grants", body)
        public = {k: v for k, v in body.items() if k != "arguments"}
        if any(type(result.get(k)) is not type(v) or result[k] != v for k, v in public.items()):
            raise GatewayError("Invalid action grant response")
        if effect_units is not None:
            echo = result.get("effect_units")
            if (type(echo) is not dict or set(echo) != set(effect_units)
                    or any(type(echo[k]) is not int or echo[k] != effect_units[k] for k in effect_units)):
                raise GatewayError("Invalid action grant response")
        elif result.get("effect_units") is not None:
            raise GatewayError("Invalid action grant response")
        if intent_id is None and result.get("intent_id") is not None:
            raise GatewayError("Invalid action grant response")
        if units_per_call == 1 and "units_per_call" in result:
            if type(result["units_per_call"]) is not int or result["units_per_call"] != 1:
                raise GatewayError("Invalid action grant response")
        if "revoked" in result and (type(result["revoked"]) not in (bool, int) or result["revoked"] not in (0, 1)):
            raise GatewayError("Invalid action grant response")
        if "used_calls" in result and (type(result["used_calls"]) is not int or not 0 <= result["used_calls"] <= max_calls):
            raise GatewayError("Invalid action grant response")
        return {**public, **{k: result[k] for k in ("revoked", "used_calls") if k in result}}


class ActionAgentClient(_Client):
    """Agent-scoped credential only. Preserve request IDs across restarts."""

    def execute(self, *, run_id, grant_id, request_id, tool, arguments):
        body = dict(run_id=_identifier(run_id), grant_id=_identifier(grant_id),
                    request_id=_identifier(request_id), tool=_tool(tool), arguments=_arguments(arguments))
        try:
            result = self._post("/v1/actions", body)
        except GatewayError as exc:
            raise UncertainAction(str(exc)) from None
        try:
            _identifier(result.get("operation_id"))
        except ValueError:
            raise UncertainAction("Invalid action response") from None
        status = result.get("status")
        if status in ("pending", "unknown"):
            raise UncertainAction("Action requires operator reconciliation")
        if status != "completed" or type(result.get("fresh")) is not bool:
            raise UncertainAction("Invalid action response")
        if (result["fresh"] and "result" not in result
                or "result" in result and not isinstance(result["result"], dict)):
            raise UncertainAction("Invalid action result")
        return {k: result[k] for k in ("operation_id", "status", "fresh", "result") if k in result}
