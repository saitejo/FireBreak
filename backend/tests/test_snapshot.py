import json
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from fastapi.testclient import TestClient

from backend.tests.test_gateway import OPERATOR, Provider, app_for, auth, grant, refund


def config(path):
    from backend.tests.test_gateway import AGENT, ISSUER, KEY

    return dict(DATA_DIR=str(path), FB_MODE="gateway", FB_WORKSPACE="workspace",
                FB_STRIPE_KEY=KEY, FB_OPERATOR_TOKEN=OPERATOR, FB_ISSUER_TOKEN=ISSUER,
                FB_AGENTS=json.dumps({"agent": AGENT}), FB_DAILY_LIMIT_CENTS="1000")


def test_operator_reads_one_consistent_snapshot(tmp_path, monkeypatch):
    app = app_for(config(tmp_path), Provider())
    with TestClient(app) as client:
        assert grant(client).status_code == 200
        ledger = app.state.ledger
        original = ledger._connection
        injected = False

        @contextmanager
        def interleaving():
            nonlocal injected
            with original() as db:
                yield db
            if not injected:
                injected = True
                ledger.reserve("workspace", "agent", "grant", "just_arrived", 100, 1000)

        monkeypatch.setattr(ledger, "_connection", interleaving)
        for expected in (0, 100):
            row = client.get("/v1/overview", headers=auth(OPERATOR)).json()
            assert injected
            assert row["used_cents"] == row["outstanding_cents"] == row["grants"][0]["spent_cents"] == expected
            assert sum(op["amount_cents"] for op in row["unresolved"]) == expected
            assert sum(e["event"] == "reserved" for e in row["events"]) == expected // 100


def test_process_exit_after_submission_no_redispatch(tmp_path):
    script = """
import os, sys
from pathlib import Path
from backend.tests.test_snapshot import config, Provider, TestClient, app_for, grant, refund
root = Path(sys.argv[1])
provider = Provider()
app = app_for(config(root), provider)
with TestClient(app) as client:
    assert grant(client).status_code == 200
    def terminate(workspace, operation, status, receipt):
        assert status == "submitted" and provider.posts == 1
        (root / 'receipt').write_text(operation)
        os._exit(77)
    app.state.ledger.finish = terminate
    refund(client)
"""
    child = subprocess.run([sys.executable, "-c", script, str(tmp_path)], timeout=15,
                           cwd=Path(__file__).resolve().parents[2])
    assert child.returncode == 77
    provider = Provider()
    with TestClient(app_for(config(tmp_path), provider)) as client:
        replay = refund(client).json()
        assert replay["operation_id"] == (tmp_path / "receipt").read_text()
        assert replay["status"] == "pending"
        assert provider.calls == []
