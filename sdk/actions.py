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

    def issue(self, *, grant_id, agent, run_id, tool, arguments, expires_at, max_calls, units_per_call=1, intent_id=None, effect_units=None, rule_ids=None, compartments=None, schema_hash=None, arg_constraints=None, proofread_stages=None):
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
        if rule_ids is not None:
            if type(rule_ids) is not list or not rule_ids or any(type(r) is not str for r in rule_ids):
                raise ValueError("Invalid rule_ids")
            body["rule_ids"] = sorted({_identifier(r) for r in rule_ids})
        if compartments is not None:
            if (type(compartments) is not list or not compartments or len(compartments) > 16
                    or any(type(c) is not str or not re.fullmatch(r"[a-z0-9_-]{1,32}", c) for c in compartments)):
                raise ValueError("Invalid compartments")
            body["compartments"] = sorted(set(compartments))
        if schema_hash is not None:
            if type(schema_hash) is not str or not re.fullmatch(r"[0-9a-f]{64}", schema_hash):
                raise ValueError("Invalid schema_hash")
            body["schema_hash"] = schema_hash
        if arg_constraints is not None:
            if type(arg_constraints) is not dict or not arg_constraints:
                raise ValueError("Invalid arg_constraints")
            body["arg_constraints"] = dict(arg_constraints)
        if proofread_stages is not None:
            if type(proofread_stages) is not int or not (0 <= proofread_stages <= 4):
                raise ValueError("Invalid proofread_stages")
            body["proofread_stages"] = proofread_stages
        if units_per_call != 1:
            body["units_per_call"] = units_per_call
        result = self._post("/v1/action-grants", body)
        public = {k: v for k, v in body.items() if k not in ("arguments", "rule_ids", "compartments", "arg_constraints")}
        if any(type(result.get(k)) is not type(v) or result[k] != v for k, v in public.items()):
            raise GatewayError("Invalid action grant response")
        if rule_ids is not None:
            echo_rules = result.get("rule_ids")
            if isinstance(echo_rules, str):
                try:
                    echo_rules = json.loads(echo_rules)
                except ValueError:
                    raise GatewayError("Invalid action grant response") from None
            if echo_rules != body["rule_ids"]:
                raise GatewayError("Invalid action grant response")
            public["rule_ids"] = list(body["rule_ids"])
        if compartments is not None:
            public["compartments"] = list(body["compartments"])
        if arg_constraints is not None:
            public["arg_constraints"] = dict(body["arg_constraints"])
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

    def execute(self, *, run_id, grant_id, request_id, tool, arguments, schema_hash=None):
        body = dict(run_id=_identifier(run_id), grant_id=_identifier(grant_id),
                    request_id=_identifier(request_id), tool=_tool(tool), arguments=_arguments(arguments))
        if schema_hash is not None:
            if type(schema_hash) is not str or not re.fullmatch(r"[0-9a-f]{64}", schema_hash):
                raise ValueError("Invalid schema_hash")
            body["schema_hash"] = schema_hash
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


class PolicyOperatorClient(_Client):
    """Operator-scoped client for A25 policy epochs, signed rules, and quarantine."""

    def create_policy_rule(self, *, rule_id, incident_id, source_doc, approver, session_id,
                           payload, supersedes_rule_id=None, derived_from_rule_id=None):
        if type(source_doc) is not str or not source_doc.strip() or len(source_doc) > 256:
            raise ValueError("Invalid source_doc")
        body = {
            "rule_id": _identifier(rule_id),
            "incident_id": _identifier(incident_id),
            "source_doc": source_doc,
            "approver": _identifier(approver),
            "session_id": _identifier(session_id),
            "payload": _arguments(payload),
        }
        if supersedes_rule_id is not None:
            body["supersedes_rule_id"] = _identifier(supersedes_rule_id)
        if derived_from_rule_id is not None:
            body["derived_from_rule_id"] = _identifier(derived_from_rule_id)
        return self._post("/v1/policy/rules", body)

    def list_policy_rules(self):
        try:
            response = self._http.get("/v1/policy/rules")
        except Exception:
            raise GatewayError("Gateway request failed") from None
        if not 200 <= response.status_code < 300:
            raise GatewayError(f"Gateway returned HTTP {response.status_code}")
        return response.json()

    def quarantine_policy_rule(self, rule_id):
        return self._post(f"/v1/policy/rules/{_identifier(rule_id)}/quarantine", {})

    def revoke_policy_rule(self, rule_id):
        return self._post(f"/v1/policy/rules/{_identifier(rule_id)}/revoke", {})

    def bump_policy_epoch(self):
        return self._post("/v1/policy/epoch/bump", {})

    def set_risk_policy(self, run_id, *, tau0, gamma, mode="power_law", re_low=4.0, re_high=12.0):
        return self._post(
            f"/v1/runs/{_identifier(run_id)}/risk-policy",
            {"tau0": tau0, "gamma": gamma, "mode": mode, "re_low": re_low, "re_high": re_high},
        )

    def record_risk_signal(self, run_id, *, score, mu0, bet=0.0, auto_bet=False):
        return self._post(
            f"/v1/runs/{_identifier(run_id)}/risk-signal",
            {"score": score, "mu0": mu0, "bet": bet, "auto_bet": auto_bet},
        )

    def set_bit_budget(self, run_id, *, max_bits):
        return self._post(f"/v1/runs/{_identifier(run_id)}/bit-budget", {"max_bits": max_bits})

    def set_fatigue(self, run_id, *, fatigue):
        return self._post(f"/v1/runs/{_identifier(run_id)}/fatigue", {"fatigue": fatigue})

    def get_risk_state(self, run_id):
        try:
            response = self._http.get(f"/v1/runs/{_identifier(run_id)}/risk-state")
        except Exception:
            raise GatewayError("Gateway request failed") from None
        if not 200 <= response.status_code < 300:
            raise GatewayError(f"Gateway returned HTTP {response.status_code}")
        return response.json()

    def verify_audit_chain(self):
        try:
            response = self._http.get("/v1/audit/verify")
        except Exception:
            raise GatewayError("Gateway request failed") from None
        if not 200 <= response.status_code < 300:
            raise GatewayError(f"Gateway returned HTTP {response.status_code}")
        return response.json()

    def export_audit(self):
        try:
            response = self._http.get("/v1/audit/export")
        except Exception:
            raise GatewayError("Gateway request failed") from None
        if not 200 <= response.status_code < 300:
            raise GatewayError(f"Gateway returned HTTP {response.status_code}")
        return response.json()

    def audit_merkle_root(self):
        try:
            response = self._http.get("/v1/audit/merkle-root")
        except Exception:
            raise GatewayError("Gateway request failed") from None
        if not 200 <= response.status_code < 300:
            raise GatewayError(f"Gateway returned HTTP {response.status_code}")
        return response.json()

    def audit_proof(self, seq):
        if type(seq) is not int or seq <= 0:
            raise ValueError("Invalid audit sequence number")
        try:
            response = self._http.get(f"/v1/audit/proof/{seq}")
        except Exception:
            raise GatewayError("Gateway request failed") from None
        if not 200 <= response.status_code < 300:
            raise GatewayError(f"Gateway returned HTTP {response.status_code}")
        return response.json()

    def proofread_step(self, grant_id, *, reviewer):
        return self._post(
            f"/v1/action-grants/{_identifier(grant_id)}/proofread-step",
            {"reviewer": _identifier(reviewer)},
        )

    def check_spectral_risk(self, run_id, *, matrix):
        return self._post(
            f"/v1/runs/{_identifier(run_id)}/spectral-risk",
            {"matrix": matrix},
        )
