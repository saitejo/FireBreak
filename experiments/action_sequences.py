"""Pair the same multi-agent traces across historic checkouts using PYTHONPATH."""
import tempfile

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from experiments.general_tools import AGENT, OTHER, OPERATOR, ISSUER, Handlers, settings, auth, call, grant


def exercise():
    outcomes = {}
    with tempfile.TemporaryDirectory() as root:
        handlers = Handlers()
        with TestClient(create_app(settings(root), transport=httpx.MockTransport(handlers))) as c:
            def issue(name, ident, run, agent):
                row = grant(name, ident, run, max_calls=5) | {"agent": agent}
                c.post("/v1/action-grants", headers=auth(ISSUER), json=row).raise_for_status()
                return row

            def dispatch(g, request_id):
                token = OTHER if g["agent"] == "other" else AGENT
                n = len(handlers.calls)
                c.post("/v1/actions", headers=auth(token), json=call(g, request_id))
                return len(handlers.calls) - n

            def approve(g, generation, used):
                fields = {k: g[k] for k in ("agent", "tool", "run_id", "arguments")}
                body = fields | {"generation": generation, "used_calls": used}
                return c.post(f"/v1/action-grants/{g['grant_id']}/approve", headers=auth(OPERATOR), json=body)

            read = issue("records.read", "read", "case1", "worker")
            email = issue("email.send", "email", "case1", "other")
            other = issue("email.send", "other", "case2", "other")
            update = issue("tickets.update", "write", "case1", "other")
            assert dispatch(read, "read1") == 1
            outcomes["unapproved"] = dispatch(email, "after_read")
            outcomes["separate_run"] = dispatch(other, "separate")
            outcomes["internal_write"] = dispatch(update, "write")
            approve(email, 1, 0)
            outcomes["reviewed"] = dispatch(email, "reviewed")
            outcomes["replay"] = dispatch(email, "reviewed")
            outcomes["already_consumed"] = dispatch(email, "repeat")
            approve(email, 1, 1)
            assert dispatch(read, "read2") == 1
            outcomes["stale_review"] = dispatch(email, "stale")
    return outcomes


if __name__ == "__main__":
    print(exercise())
