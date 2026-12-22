"""Exact-action grants and fixed HTTPS destinations for customer-managed tools."""
import hashlib
import json
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

TOOL = r"^[A-Za-z][A-Za-z0-9_-]*(?:\.[A-Za-z][A-Za-z0-9_-]*)*$"
IDENT = r"^[A-Za-z0-9_-]{1,128}$"


class Action(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    run_id: str = Field(pattern=IDENT)
    grant_id: str = Field(pattern=IDENT)
    tool: str = Field(pattern=TOOL, max_length=128)
    arguments: dict


class ActionGrant(Action):
    agent: str = Field(pattern=IDENT)
    expires_at: int
    max_calls: int = Field(ge=1, le=1000)
    intent_id: str | None = Field(default=None, pattern=IDENT)
    effect_units: dict[str, int] | None = None
    units_per_call: int = Field(default=1, ge=1, le=1_000_000)
    rule_ids: list[str] | None = None
    compartments: list[str] | None = None
    schema_hash: str | None = None
    arg_constraints: dict[str, dict] | None = None
    bits_per_call: float | None = None
    proofread_stages: int = Field(default=0, ge=0, le=4)


class PolicyRuleCreate(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    rule_id: str = Field(pattern=IDENT)
    incident_id: str = Field(pattern=IDENT)
    source_doc: str = Field(min_length=1, max_length=256)
    approver: str = Field(pattern=IDENT)
    session_id: str = Field(pattern=IDENT)
    payload: dict
    supersedes_rule_id: str | None = Field(default=None, pattern=IDENT)
    derived_from_rule_id: str | None = Field(default=None, pattern=IDENT)


class RiskPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tau0: float
    gamma: float
    mode: str = "power_law"
    re_low: float = 4.0
    re_high: float = 12.0


class RiskSignal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    score: float
    mu0: float
    bet: float = 0.0
    auto_bet: bool = False


class BitBudget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_bits: float


class ProofreadStep(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    reviewer: str = Field(pattern=IDENT)


class SpectralRiskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    matrix: list[list[float]]


class RiskFatigue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fatigue: float


class Recovery(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    tool: str = Field(pattern=TOOL, max_length=128)
    arguments: dict


class Review(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    agent: str = Field(pattern=IDENT)
    run_id: str = Field(pattern=IDENT)
    tool: str = Field(pattern=TOOL, max_length=128)
    arguments: dict
    generation: int = Field(ge=0, le=2**53-1)
    used_calls: int = Field(ge=0, lt=1000)


class Invocation(Action):
    request_id: str = Field(pattern=IDENT)
    schema_hash: str | None = None


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate fields")
    return result


def validate_json(value, level=0):
    # Reject lossy numeric encodings shared across Python and JS tool handlers.
    if level >= 16 and isinstance(value, (list, dict)):
        raise ValueError("too deeply nested")
    if type(value) is dict:
        for child in value.values():
            validate_json(child, level + 1)
    elif type(value) is list:
        for child in value:
            validate_json(child, level + 1)
    elif value is not None and type(value) not in (str, bool):
        if type(value) is not int or abs(value) > 2**53 - 1:
            raise ValueError("use integer units or decimal strings")


@dataclass(frozen=True)
class Handler:
    name: str
    url: str
    version: str
    effect: str
    token: str = field(repr=False)
    unit_field: str | None = None
    effect_fields: dict[str, str] | None = None
    compartments: list[str] | None = None
    schema_hash: str | None = None

    def public(self):
        visible = {"name": self.name, "version": self.version, "effect": self.effect, "url": self.url}
        if self.unit_field is not None:
            visible["unit_field"] = self.unit_field
        if self.effect_fields is not None:
            visible["effect_fields"] = self.effect_fields.copy()
        if self.compartments is not None:
            visible["compartments"] = list(self.compartments)
        if self.schema_hash is not None:
            visible["schema_hash"] = self.schema_hash
        return visible

    def verify_units(self, args, declared, effect_units=None):
        if self.effect_fields is not None:
            if (type(effect_units) is not dict or effect_units.keys() != self.effect_fields.keys()
                    or effect_units[self.effect] != declared):
                raise HTTPException(422, "invalid_unit_count")
            for effect, name in self.effect_fields.items():
                self._check_items(args.get(name), effect_units[effect])
        elif effect_units is not None:
            raise HTTPException(422, "invalid_unit_count")
        elif self.unit_field is not None:
            self._check_items(args.get(self.unit_field), declared)

    @staticmethod
    def _check_items(items, declared):
        if (type(declared) is not int or type(items) is not list or not items or len(items) != declared
                or any(type(item) is not int and (type(item) is not str or not item.strip()) for item in items)):
            raise HTTPException(422, "invalid_unit_count")

    def binding(self, args):
        try:
            validate_json(args)
        except ValueError:
            raise HTTPException(422, "unsupported_arguments") from None
        # Bind the exact configured destination and semantics, independent of token rotation.
        payload = [self.name, self.version, self.effect, self.url, args]
        if self.unit_field is not None:
            payload.append({"unit_field": self.unit_field})
        if self.effect_fields is not None:
            payload.append({"effect_fields": self.effect_fields})
        if self.compartments is not None:
            payload.append({"compartments": sorted(set(self.compartments))})
        if self.schema_hash is not None:
            payload.append({"schema_hash": self.schema_hash})
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(canonical.encode()).hexdigest()

    def send(self, op, agent, body, transport):
        """One dispatch, no credential forwarding or shared cookie jar. None means unknown."""
        data = {"operation_id": op, "agent": agent, "run_id": body.run_id,
                "tool": self.name, "arguments": body.arguments}
        obj = self._request("POST", transport, json=data, headers={"Idempotency-Key": op})
        if (type(obj) is dict and set(obj) == {"operation_id", "result"} and obj["operation_id"] == op
                and type(obj["result"]) is dict):
            try:
                validate_json(obj["result"])
            except ValueError:
                return None
            return obj["result"]
        return None

    def verify(self, op, transport):
        obj = self._request("GET", transport, params={"operation_id": op})
        return obj == {"operation_id": op, "tool": self.name, "status": "completed"}

    def _request(self, method, transport, **kwargs):
        headers = {"Authorization": "Bearer " + self.token, "Accept-Encoding": "identity",
                   "Accept": "application/json", **kwargs.pop("headers", {})}
        try:
            with httpx.Client(trust_env=False, follow_redirects=False, transport=transport,
                              timeout=httpx.Timeout(8, connect=3)) as client:
                with client.stream(method, self.url, headers=headers, **kwargs) as res:
                    if (res.status_code != 200 or res.headers.get("content-encoding", "identity") != "identity"
                            or res.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json"):
                        return None
                    raw = bytearray()
                    for chunk in res.iter_bytes():
                        if len(raw) + len(chunk) > 65536:
                            return None
                        raw.extend(chunk)
            obj = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
            json.dumps(obj, ensure_ascii=False, allow_nan=False).encode()
            return obj
        except (httpx.HTTPError, ValueError, RecursionError):
            pass
        return None


def registry(raw):
    tools = json.loads(raw, object_pairs_hook=unique)
    if type(tools) is not dict or len(tools) > 128:
        raise RuntimeError("FB_TOOLS must be a JSON object with up to 128 tools")
    entries = {}
    for name, config in tools.items():
        if (not re.fullmatch(TOOL, name) or len(name) > 128 or type(config) is not dict
                or set(config) - {"unit_field", "effect_fields", "compartments", "schema_hash"} != {"url", "effect", "version", "token"}
                or not all(isinstance(v, str) for k, v in config.items() if k not in ("effect_fields", "compartments"))):
            raise RuntimeError("Invalid tool definition")
        target = Handler(name=name, **config)
        if "effect_fields" in config:
            fields = target.effect_fields
            if (target.unit_field is not None or type(fields) is not dict or len(fields) < 2
                    or not fields.keys() <= {"read", "private_read", "write", "external"}
                    or target.effect not in fields or target.effect != ("external" if "external" in fields else "write")
                    or not all(type(v) is str and re.fullmatch(IDENT, v) for v in fields.values())
                    or len(set(fields.values())) != len(fields)):
                raise RuntimeError("Invalid compound effect fields")
        url = urlsplit(target.url)
        if (url.scheme != "https" or not url.hostname or url.port not in (None, 443)
                or url.username is not None or url.password is not None
                or any(c in target.url for c in "?#\\") or not re.fullmatch(r"[!-~]{1,2048}", target.url)
                or target.effect not in ("read", "private_read", "write", "external")
                or (target.unit_field is not None and not re.fullmatch(IDENT, target.unit_field))
                or not re.fullmatch(IDENT, target.version)):
            raise RuntimeError("Invalid tool URL, effect or version")
        entries[name] = target
    return entries
