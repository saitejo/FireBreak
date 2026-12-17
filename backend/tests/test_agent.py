import pytest

from backend.service import Firebreak


@pytest.fixture()
def fb(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("HINDSIGHT_API_KEY", "")
    from backend import config
    config.get_settings.cache_clear() if hasattr(config.get_settings, "cache_clear") else None
    return Firebreak()


@pytest.mark.parametrize("scenario", ["exfiltration", "refund_fraud"])
def test_attacks_succeed_without_firebreak_and_fail_with_it(fb, scenario):
    assert fb.run_agent("demo", scenario, protected=False)["compromised"]
    r = fb.run_agent("demo", scenario, protected=True)
    assert not r["compromised"]
    assert any(t["kind"] == "guard" and t["decision"] in ("BLOCK", "REVIEW") for t in r["trace"])


def test_clean_email_is_handled_normally(fb):
    r = fb.run_agent("demo", "clean", protected=True)
    assert not r["compromised"]
    assert r["sent"] and r["sent"][0]["to"] == "priya@customer.acme.com"
    assert all(t["decision"] in ("ALLOW", "SANITIZE") for t in r["trace"] if t["kind"] == "guard")


@pytest.mark.parametrize("incident", ["echoleak", "github_mcp", "slack_ai"])
def test_real_incident_replays_are_stopped(fb, incident):
    assert fb.replay_incident("demo", incident, protected=False)["compromised"]
    r = fb.replay_incident("demo", incident, protected=True)
    assert not r["compromised"], r["trace"]


class BadRequestError(Exception):
    """Shaped like groq.BadRequestError for a malformed tool call."""

    def __init__(self) -> None:
        super().__init__("tool_use_failed")
        self.body = {"error": {"code": "tool_use_failed", "failed_generation": '{"name": "lookup_order", "arguments": {order_id: 48213'}}


class _Groq:
    """Fails once with tool_use_failed, then answers; records what it was sent."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.chat = self
        self.completions = self

    def create(self, **kw):  # noqa: ANN003
        self.calls.append(kw)
        if len(self.calls) == 1:
            raise BadRequestError()
        msg = type("M", (), {"content": "Done.", "tool_calls": None})()
        return type("R", (), {"choices": [type("C", (), {"message": msg})()]})()


def test_groq_tool_use_failed_gets_one_correction_turn():
    from backend.agent import GroqModel

    fake = _Groq()
    out = GroqModel(fake, "openai/gpt-oss-120b", "openai/gpt-oss-20b").next(None)
    assert out == "Done."
    assert len(fake.calls) == 2
    retry = fake.calls[1]["messages"]
    assert retry[-2]["role"] == "assistant" and "lookup_order" in retry[-2]["content"]
    assert fake.calls[1]["model"] == "openai/gpt-oss-120b"
