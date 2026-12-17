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
