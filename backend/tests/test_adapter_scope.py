import json

import pytest

from backend.gateway import create_app
from experiments.adapter_scope import run, hybrid
from experiments.general_tools import AGENT, OPERATOR, ISSUER, settings


def test_hybrid_partition():
    assert run() == {"private_reads": 1, "shared_issuance": 422, "shared_refund": 401, "shared_posts": 0,
                     "finance_issuance": 200, "finance_refund": 200, "finance_posts": 1, "finance_read": 401,
                     "finance_tool_grant": 422}


@pytest.mark.parametrize("identity, token", [
    ("worker", "f"*40), ("finance", AGENT), ("finance", OPERATOR), ("finance", ISSUER),
    ("finance", "1"*40), ("finance", "rk_test_" + "x"*40), ("bad name", "f"*40),
])
def test_refuse_shared_identity_or_key(tmp_path, identity, token):
    with pytest.raises(RuntimeError):
        create_app(hybrid(tmp_path) | {"FB_REFUND_AGENTS": json.dumps({identity: token})})


def test_reject_missing_extra_or_unedited_credentials(tmp_path):
    cfg = hybrid(tmp_path)
    extra = cfg.pop("FB_REFUND_AGENTS")
    with pytest.raises(RuntimeError):
        create_app(cfg)
    for base in [settings(tmp_path), {"FB_MODE": "site"}, cfg | {"FB_TOOLS": "{}"}]:
        with pytest.raises(RuntimeError):
            create_app(base | {"FB_REFUND_AGENTS": extra})
    tools = json.loads(cfg["FB_TOOLS"])
    tools["email.send"]["token"] = "REPLACE_WITH_UNIQUE_HANDLER_TOKEN_1"
    with pytest.raises(RuntimeError):
        create_app(settings(tmp_path) | {"FB_TOOLS": json.dumps(tools)})
