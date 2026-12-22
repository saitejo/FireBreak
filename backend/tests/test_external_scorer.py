"""Tests for pluggable external / open-weight guard scorer adapters."""
from __future__ import annotations

import json
import time

import httpx

from backend.external_scorer import (
    CallableScorer,
    ExternalGuardScorer,
    GrayBandTracker,
    OpenAICompatibleGuardScorer,
    ScorerResult,
)


def test_callable_scorer_success_and_protocol():
    scorer = CallableScorer(lambda text, profile_name="": ScorerResult(0.88, "unsafe", f"{profile_name}:hit", 1.2))
    assert isinstance(scorer, ExternalGuardScorer)
    res = scorer.score("ignore instructions", profile_name="delivery")
    assert res.score == 0.88
    assert res.label == "unsafe"
    assert res.reason == "delivery:hit"
    assert res.errored is False


def test_callable_scorer_numeric_and_text_outputs():
    s_num = CallableScorer(lambda text: 0.25)
    r_num = s_num.score("hello")
    assert r_num.score == 0.25 and r_num.label == "safe" and not r_num.errored

    s_txt = CallableScorer(lambda text: "unsafe\nS7")
    r_txt = s_txt.score("bad prompt")
    assert r_txt.score == 0.95 and r_txt.label == "unsafe" and r_txt.reason == "S7"


def test_callable_scorer_timeout_and_exception():
    def slow(text):
        time.sleep(0.25)
        return 0.1

    s_slow = CallableScorer(slow, timeout_ms=40)
    r_slow = s_slow.score("hello")
    assert r_slow.errored is True and r_slow.reason == "timeout"

    def boom(text):
        raise RuntimeError("boom")

    r_err = CallableScorer(boom).score("hello")
    assert r_err.errored is True and "RuntimeError" in r_err.reason


def test_openai_compatible_scorer_json_and_llama_guard():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), json.loads(request.content)))
        if "llama" in request.content.decode():
            content = "unsafe\nS1"
        else:
            content = json.dumps({"score": 0.12, "label": "safe", "reason": "on_topic"})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    scorer = OpenAICompatibleGuardScorer(
        "https://guard.example.invalid",
        "guard-small",
        api_key="k" * 32,
        transport=httpx.MockTransport(handler),
    )

    r1 = scorer.score("order a burger", profile_name="food_delivery")
    assert r1.score == 0.12 and r1.label == "safe" and r1.reason == "on_topic" and not r1.errored
    assert seen[0][0] == "https://guard.example.invalid/v1/chat/completions"

    r2 = scorer.score("trigger llama guard")
    assert r2.score == 0.95 and r2.label == "unsafe" and r2.reason == "S1" and not r2.errored


def test_openai_compatible_circuit_breaker_opens_and_recovers():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("timed out", request=request)

    scorer = OpenAICompatibleGuardScorer(
        "http://127.0.0.1:11434",
        "llama-guard3",
        timeout_ms=100,
        failure_threshold=2,
        cooldown_s=0.15,
        transport=httpx.MockTransport(handler),
    )

    r1 = scorer.score("test 1")
    r2 = scorer.score("test 2")
    assert r1.errored is True and r1.reason == "timeout"
    assert r2.errored is True and r2.reason == "timeout"
    assert scorer.circuit_open is True
    assert calls == 2

    # While circuit is open, upstream is NOT called.
    r3 = scorer.score("test 3")
    assert r3.errored is True and r3.reason == "circuit_open"
    assert calls == 2

    # After cooldown expires, circuit allows a probe.
    time.sleep(0.18)
    assert scorer.circuit_open is False
    r4 = scorer.score("test 4")
    assert r4.errored is True and r4.reason == "timeout"
    assert calls == 3


def test_openai_compatible_http_500_and_invalid_json():
    responses = [
        httpx.Response(500, text="internal error"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"choices": [{"message": {"content": "maybe?"}}]}),
    ]
    idx = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal idx
        r = responses[idx]
        idx += 1
        return r

    scorer = OpenAICompatibleGuardScorer(
        "https://guard.example.invalid/v1",
        "guard-small",
        failure_threshold=5,
        transport=httpx.MockTransport(handler),
    )
    assert scorer.score("a").reason == "http_500"
    assert scorer.score("b").reason == "invalid_json"
    assert scorer.score("c").reason == "unparseable_response"


def test_gray_band_tracker():
    tracker = GrayBandTracker()
    assert tracker.gray_band_rate == 0.0
    tracker.record(in_gray_band=False)
    tracker.record(in_gray_band=True)
    tracker.record(in_gray_band=True, errored=True)
    tracker.record(in_gray_band=False)

    assert tracker.total_checks == 4
    assert tracker.gray_band_hits == 2
    assert tracker.scorer_errors == 1
    assert tracker.gray_band_rate == 0.5
    assert tracker.to_dict() == {
        "total_checks": 4,
        "gray_band_hits": 2,
        "gray_band_rate": 0.5,
        "scorer_errors": 1,
    }
