"""Pair independent runs with an issuer-linked family. No live provider traffic."""
import json
import tempfile

import httpx
from fastapi.testclient import TestClient

from backend.gateway import Run, create_app
from experiments.general_tools import AGENT, OTHER, ISSUER, OPERATOR, Handlers, settings, auth, call, grant


def exercise():
    results = {}
    with tempfile.TemporaryDirectory() as root:
        handlers = Handlers()
        config = settings(root) | {"FB_REQUIRE_RUN_BUDGET": "yes"}

        def service():
            return TestClient(create_app(config, transport=httpx.MockTransport(handlers)))

        def dispatch(g, ident):
            before = len(handlers.calls)
            token = OTHER if g["agent"] == "other" else AGENT
            resp = c.post("/v1/actions", headers=auth(token), json=call(g, ident))
            assert resp.status_code in (200, 403), resp.status_code
            return len(handlers.calls) - before

        def issue(run, tool, ident, cost=1):
            g = grant(tool, ident, run, max_calls=8) | {"units_per_call": cost}
            if run == "right":
                g["agent"] = "other"
            c.post("/v1/action-grants", headers=auth(ISSUER), json=g).raise_for_status()
            return g

        def approve(g):
            grants = c.get("/v1/overview", headers=auth(OPERATOR)).raise_for_status().json()["actions"]["grants"]
            view = next(row for row in grants if row["grant_id"] == g["grant_id"])
            body = {k: g[k] for k in ("agent", "run_id", "tool", "arguments")}
            body.update(generation=view["generation"], used_calls=view["used_calls"])
            c.post(f"/v1/action-grants/{g['grant_id']}/approve", headers=auth(OPERATOR), json=body).raise_for_status()

        with service() as c:
            limits = dict(read=5, private_read=10, write=5, external=10)
            for run in ("root", "left", "right", "independent"):
                body = dict(run_id=run, limits=limits)
                if run in ("left", "right") and "parent_run_id" in Run.model_fields:
                    body["parent_run_id"] = "root"
                c.post("/v1/action-runs", headers=auth(ISSUER), json=body).raise_for_status()
            reads = {run: issue(run, "records.read", "read_" + run) for run in ("root", "left", "right")}
            send = issue("right", "email.send", "send")
            distinct = issue("right", "files.share", "distinct")
            control = issue("independent", "email.send", "control")
            write_left = issue("left", "tickets.update", "wl", 3)
            write_right = issue("right", "tickets.update", "wr", 3)
            write_root = issue("root", "tickets.update", "wp", 2)
            assert dispatch(write_left, "wl") == 1
            assert dispatch(reads["left"], "private") == 1
        with service() as c:
            results["replay"] = dispatch(write_left, "wl")
            results["write_units"] = 3 + 3*dispatch(write_right, "wr") + 2*dispatch(write_root, "wp")
            results["unreviewed_sibling"] = dispatch(send, "first")
            results["independent"] = dispatch(control, "control")
            assert dispatch(reads["right"], "local") == 1
            results["unreviewed_same_run"] = dispatch(send, "local_deny")
            approve(send)
            results["cross_grant"] = dispatch(distinct, "different")
            assert dispatch(reads["root"], "new_read") == 1
            results["stale"] = dispatch(send, "stale")
            approve(send)
            results["reviewed"] = dispatch(send, "reviewed")
            c.delete("/v1/action-runs/left", headers=auth(OPERATOR)).raise_for_status()
            results["child_stopped"] = dispatch(reads["left"], "after_child")
            results["sibling_available"] = dispatch(reads["right"], "still_live")
            c.delete("/v1/action-runs/root", headers=auth(OPERATOR)).raise_for_status()
        with service() as c:
            results["after_root_stop"] = dispatch(reads["right"], "after_root")
            results["prior_receipt"] = dispatch(send, "reviewed")
            results["independent_after_stop"] = dispatch(control, "second")
    return results


if __name__ == "__main__":
    print(json.dumps(exercise(), sort_keys=True))
