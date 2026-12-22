"""Paired hybrid credential-scope check, entirely in process."""
import json
import tempfile
import time
from urllib.parse import parse_qs

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from experiments.general_tools import AGENT, ISSUER, Handlers, auth, call, grant, settings

FINANCE = "f"*40


def hybrid(root):
    return settings(root) | {"FB_STRIPE_KEY": "rk_test_" + "x"*40, "FB_DAILY_LIMIT_CENTS": "1000",
                             "FB_REFUND_AGENTS": json.dumps({"finance": FINANCE})}


def run():
    handlers = Handlers()
    refunds = []

    def offline(req):
        if req.url.host != "api.stripe.com":
            return handlers(req)
        if req.url.path == "/v1/charges/ch_123" and req.method == "GET":
            return httpx.Response(200, json={"id": "ch_123", "object": "charge", "paid": True,
                                            "captured": True, "livemode": False, "currency": "usd"})
        assert req.url.path == "/v1/refunds" and req.method == "POST"
        body = parse_qs(req.content.decode())
        refunds.append(body["metadata[firebreak_operation]"][0])
        return httpx.Response(200, json={"object": "refund", "id": "re_"+refunds[-1], "currency": "usd",
                              "charge": "ch_123", "amount": 100, "metadata": {"firebreak_operation": refunds[-1]}})

    with tempfile.TemporaryDirectory() as root:
        with TestClient(create_app(hybrid(root), transport=httpx.MockTransport(offline))) as c:
            def issue_refund(agent):
                return c.post("/v1/grants", headers=auth(ISSUER), json={"grant_id": agent, "agent": agent,
                              "charge": "ch_123", "limit_cents": 200, "expires_at": int(time.time())+300})

            def refund(agent, token):
                return c.post("/v1/refunds", headers=auth(token),
                              json={"grant_id": agent, "request_id": agent, "amount_cents": 100})

            private = grant("records.read", "p")
            c.post("/v1/action-grants", headers=auth(ISSUER), json=private).raise_for_status()
            c.post("/v1/actions", headers=auth(AGENT), json=call(private, "read")).raise_for_status()
            out = {"private_reads": len(handlers.calls), "shared_issuance": issue_refund("worker").status_code,
                   "shared_refund": refund("worker", AGENT).status_code, "shared_posts": len(refunds),
                   "finance_issuance": issue_refund("finance").status_code,
                   "finance_refund": refund("finance", FINANCE).status_code, "finance_posts": 0}
            out["finance_posts"] = len(refunds)-out["shared_posts"]
            out["finance_read"] = c.post("/v1/actions", headers=auth(FINANCE), json=call(private, "r2")).status_code
            out["finance_tool_grant"] = c.post("/v1/action-grants", headers=auth(ISSUER),
                                                json=private | {"agent": "finance", "grant_id": "p2"}).status_code
            return out


if __name__ == "__main__":
    print(run())
