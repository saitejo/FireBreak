"""Role-separated Firebreak refund clients. Keep issuer credentials off agents."""
from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

import httpx


class GatewayError(Exception):
    """Sanitized gateway failure. Do not infer that a payment was not attempted."""


class UncertainRefund(GatewayError):
    """Outcome requires checking the operator ledger with the same request ID."""


def _origin(url):
    try:
        p = urlsplit(url)
        host = p.hostname
        port = p.port
        local = host == "localhost"
        if host:
            try:
                local = local or ipaddress.ip_address(host).is_loopback
            except ValueError:
                pass
        if (not host or p.username is not None or p.password is not None
                or p.path not in ("", "/") or "?" in url or "#" in url
                or any(c.isspace() or ord(c) < 32 for c in url)
                or "\\" in url or (p.scheme != "https" and not (p.scheme == "http" and local))
                or (port is not None and not 1 <= port <= 65535)):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("Expected HTTPS origin or HTTP loopback origin") from None
    return url.rstrip("/")


def _identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise ValueError("Invalid identifier")
    return value


def _cents(value):
    if type(value) is not int or not 0 < value <= 99_999_999:
        raise ValueError("Invalid amount")
    return value


class _Client:
    def __init__(self, base_url, token, *, timeout=10.0, transport=None):
        origin = _origin(base_url)
        if not isinstance(token, str) or not re.fullmatch(r"[!-~]{32,256}", token):
            raise ValueError("Invalid credential")
        self._http = httpx.Client(base_url=origin, headers={"Authorization": "Bearer " + token},
                                  timeout=timeout, transport=transport, follow_redirects=False,
                                  trust_env=False)

    def close(self):
        self._http.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def _post(self, path, body, *, refund=False):
        error = UncertainRefund if refund else GatewayError
        try:
            response = self._http.post(path, json=body)
        except httpx.HTTPError:
            raise error("Gateway request failed") from None
        if not 200 <= response.status_code < 300:
            raise error(f"Gateway returned HTTP {response.status_code}")
        try:
            result = response.json()
        except ValueError:
            raise error("Invalid gateway response") from None
        if not isinstance(result, dict):
            raise error("Invalid gateway response")
        return result


class IssuerClient(_Client):
    """Use only in a trusted backend that has independently approved the charge."""

    def issue(self, *, grant_id, agent, charge, limit_cents, expires_at):
        if not isinstance(charge, str) or not re.fullmatch(r"ch_[A-Za-z0-9]{1,120}", charge):
            raise ValueError("Invalid charge")
        if type(expires_at) is not int or expires_at <= 0:
            raise ValueError("Invalid expiry")
        body = dict(grant_id=_identifier(grant_id), agent=_identifier(agent), charge=charge,
                    limit_cents=_cents(limit_cents), expires_at=expires_at)
        result = self._post("/v1/grants", body)
        if any(result.get(k) != v for k, v in body.items()):
            raise GatewayError("Invalid grant response")
        return body


class AgentClient(_Client):
    """Use an agent-scoped token. Request IDs must survive retries and restarts."""

    def refund(self, *, grant_id, request_id, amount_cents):
        body = dict(grant_id=_identifier(grant_id), request_id=_identifier(request_id),
                    amount_cents=_cents(amount_cents))
        result = self._post("/v1/refunds", body, refund=True)
        operation = result.get("operation_id")
        if (not isinstance(operation, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", operation)
                or type(result.get("amount_cents")) is not int
                or result["amount_cents"] != amount_cents):
            raise UncertainRefund("Invalid refund response")
        status = result.get("status")
        if status in ("pending", "unknown"):
            raise UncertainRefund("Refund requires operator reconciliation")
        if status == "declined":
            raise GatewayError("Refund declined")
        if status != "submitted":
            raise UncertainRefund("Invalid refund status")
        return {"operation_id": operation, "status": status, "amount_cents": amount_cents}
