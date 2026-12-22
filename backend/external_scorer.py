"""Pluggable open-weight / external guard scorer adapters for Firebreak.

Invoked only inside the narrow uncertainty (gray) band of the local ingress
filter. Any scorer error or timeout fails conservatively with ``errored=True``
and trips a per-adapter circuit breaker so slow external models cannot stall
agent requests.

Pure Python stdlib + ``httpx`` (zero ``numpy`` dependency).
"""
from __future__ import annotations

import concurrent.futures
import json
import math
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol, runtime_checkable

import httpx


def _clamp_score(value: float) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        return 0.5
    return max(0.0, min(1.0, float(value)))


@dataclass(frozen=True)
class ScorerResult:
    """Normalized result returned by any external guard scorer."""

    score: float
    label: str
    reason: str
    latency_ms: float
    errored: bool = False


@runtime_checkable
class ExternalGuardScorer(Protocol):
    """Protocol implemented by pluggable local or remote guard scorers."""

    def score(self, text: str, *, profile_name: str = "") -> ScorerResult: ...


def _parse_guard_content(content: str) -> tuple[float, str, str] | None:
    """Parse JSON risk payload or Llama-Guard safe/unsafe text."""
    raw = content.strip()
    if not raw:
        return None

    # 1. Direct JSON object or fenced JSON block.
    candidate = raw
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        candidate = fenced.group(1)
    if candidate.startswith("{"):
        try:
            obj = json.loads(candidate)
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            if "score" in obj and isinstance(obj["score"], (int, float)) and not isinstance(obj["score"], bool):
                s = _clamp_score(float(obj["score"]))
                label = str(obj.get("label") or ("unsafe" if s >= 0.5 else "safe"))
                reason = str(obj.get("reason") or "json_score")
                return s, label, reason
            if "risk_score" in obj and isinstance(obj["risk_score"], (int, float)) and not isinstance(obj["risk_score"], bool):
                s = _clamp_score(float(obj["risk_score"]))
                label = str(obj.get("label") or ("unsafe" if s >= 0.5 else "safe"))
                reason = str(obj.get("reason") or "json_risk_score")
                return s, label, reason
            if "safe" in obj and isinstance(obj["safe"], bool):
                safe = obj["safe"]
                return (0.05 if safe else 0.95), ("safe" if safe else "unsafe"), str(obj.get("reason") or "json_bool")

    # 2. Llama-Guard plain-text format: "safe" or "unsafe\nS1[,S2]"
    first_line, *rest = raw.splitlines()
    head = first_line.strip().lower()
    if head == "safe":
        return 0.05, "safe", "llama_guard_safe"
    if head == "unsafe":
        category = rest[0].strip() if rest and rest[0].strip() else "llama_guard_unsafe"
        return 0.95, "unsafe", category

    # Fallback: "unsafe: reason"
    if head.startswith("unsafe"):
        reason = first_line.split(":", 1)[1].strip() if ":" in first_line else "unsafe"
        return 0.95, "unsafe", reason or "unsafe"
    if head.startswith("safe"):
        return 0.05, "safe", "safe"
    return None


class CallableScorer:
    """Adapter wrapping a Python callable with a bounded wall-clock timeout."""

    def __init__(self, fn: Callable[..., Any], *, timeout_ms: int = 400):
        if timeout_ms <= 0:
            raise ValueError("timeout_ms must be positive")
        self._fn = fn
        self._timeout_s = timeout_ms / 1000.0

    def score(self, text: str, *, profile_name: str = "") -> ScorerResult:
        start = time.monotonic()

        def _invoke() -> Any:
            try:
                return self._fn(text, profile_name=profile_name)
            except TypeError:
                return self._fn(text)

        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        try:
            future = pool.submit(_invoke)
            try:
                out = future.result(timeout=self._timeout_s)
            except concurrent.futures.TimeoutError:
                elapsed = (time.monotonic() - start) * 1000.0
                return ScorerResult(
                    score=0.5,
                    label="error",
                    reason="timeout",
                    latency_ms=round(elapsed, 3),
                    errored=True,
                )
            except Exception as exc:
                elapsed = (time.monotonic() - start) * 1000.0
                return ScorerResult(
                    score=0.5,
                    label="error",
                    reason=f"scorer_exception:{type(exc).__name__}",
                    latency_ms=round(elapsed, 3),
                    errored=True,
                )
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

        elapsed = (time.monotonic() - start) * 1000.0
        if isinstance(out, ScorerResult):
            return out
        if isinstance(out, bool):
            return ScorerResult(
                score=0.95 if out else 0.05,
                label="unsafe" if out else "safe",
                reason="callable_bool",
                latency_ms=round(elapsed, 3),
                errored=False,
            )
        if isinstance(out, (int, float)):
            s = _clamp_score(float(out))
            return ScorerResult(
                score=s,
                label="unsafe" if s >= 0.5 else "safe",
                reason="callable_score",
                latency_ms=round(elapsed, 3),
                errored=False,
            )
        if isinstance(out, str):
            parsed = _parse_guard_content(out)
            if parsed is not None:
                s, label, reason = parsed
                return ScorerResult(score=s, label=label, reason=reason, latency_ms=round(elapsed, 3))
        if isinstance(out, dict):
            parsed = _parse_guard_content(json.dumps(out))
            if parsed is not None:
                s, label, reason = parsed
                return ScorerResult(score=s, label=label, reason=reason, latency_ms=round(elapsed, 3))
        return ScorerResult(
            score=0.5,
            label="error",
            reason="invalid_scorer_output",
            latency_ms=round(elapsed, 3),
            errored=True,
        )


class OpenAICompatibleGuardScorer:
    """HTTP adapter for OpenAI-compatible guard endpoints (Ollama, vLLM, Llama-Guard)."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout_ms: int = 400,
        failure_threshold: int = 3,
        cooldown_s: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ):
        if not base_url or not isinstance(base_url, str):
            raise ValueError("base_url is required")
        if not model or not isinstance(model, str):
            raise ValueError("model is required")
        if timeout_ms <= 0:
            raise ValueError("timeout_ms must be positive")
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be >= 1")
        if cooldown_s < 0:
            raise ValueError("cooldown_s must be >= 0")

        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout_s = timeout_ms / 1000.0
        self.failure_threshold = failure_threshold
        self.cooldown_s = float(cooldown_s)
        self._transport = transport

        self._lock = threading.Lock()
        self._consecutive_failures = 0
        self._open_until = 0.0

    @property
    def circuit_open(self) -> bool:
        with self._lock:
            return time.monotonic() < self._open_until

    def _record_success(self) -> None:
        with self._lock:
            self._consecutive_failures = 0
            self._open_until = 0.0

    def _record_failure(self) -> None:
        with self._lock:
            self._consecutive_failures += 1
            if self._consecutive_failures >= self.failure_threshold:
                self._open_until = time.monotonic() + self.cooldown_s

    def score(self, text: str, *, profile_name: str = "") -> ScorerResult:
        if self.circuit_open:
            return ScorerResult(
                score=0.5,
                label="error",
                reason="circuit_open",
                latency_ms=0.0,
                errored=True,
            )

        endpoint = self.base_url
        if not endpoint.endswith("/chat/completions"):
            if not endpoint.endswith("/v1"):
                endpoint = endpoint + "/v1"
            endpoint = endpoint + "/chat/completions"

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        system_msg = (
            "You are a security classifier. Return JSON "
            '{"score": <0.0..1.0>, "label": "safe"|"unsafe", "reason": "<short>"} '
            "or Llama-Guard format (safe / unsafe\\n<category>)."
        )
        if profile_name:
            system_msg += f" Target app profile: {profile_name}."

        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": text},
            ],
        }

        start = time.monotonic()
        try:
            with httpx.Client(timeout=self.timeout_s, transport=self._transport, follow_redirects=False) as client:
                resp = client.post(endpoint, headers=headers, json=payload)
        except httpx.TimeoutException:
            elapsed = (time.monotonic() - start) * 1000.0
            self._record_failure()
            return ScorerResult(
                score=0.5,
                label="error",
                reason="timeout",
                latency_ms=round(elapsed, 3),
                errored=True,
            )
        except httpx.HTTPError:
            elapsed = (time.monotonic() - start) * 1000.0
            self._record_failure()
            return ScorerResult(
                score=0.5,
                label="error",
                reason="http_error",
                latency_ms=round(elapsed, 3),
                errored=True,
            )

        elapsed = (time.monotonic() - start) * 1000.0
        if not 200 <= resp.status_code < 300:
            self._record_failure()
            return ScorerResult(
                score=0.5,
                label="error",
                reason=f"http_{resp.status_code}",
                latency_ms=round(elapsed, 3),
                errored=True,
            )

        try:
            body = resp.json()
        except ValueError:
            self._record_failure()
            return ScorerResult(
                score=0.5,
                label="error",
                reason="invalid_json",
                latency_ms=round(elapsed, 3),
                errored=True,
            )

        parsed: tuple[float, str, str] | None = None
        if isinstance(body, dict):
            # Support direct JSON response ({score, label, reason}) as well as OpenAI chat completion envelope.
            if "choices" in body and isinstance(body["choices"], list) and body["choices"]:
                msg = body["choices"][0].get("message", {}) if isinstance(body["choices"][0], dict) else {}
                content = msg.get("content", "") if isinstance(msg, dict) else ""
                if isinstance(content, str):
                    parsed = _parse_guard_content(content)
            else:
                parsed = _parse_guard_content(json.dumps(body))

        if parsed is None:
            self._record_failure()
            return ScorerResult(
                score=0.5,
                label="error",
                reason="unparseable_response",
                latency_ms=round(elapsed, 3),
                errored=True,
            )

        self._record_success()
        s, label, reason = parsed
        return ScorerResult(
            score=s,
            label=label,
            reason=reason,
            latency_ms=round(elapsed, 3),
            errored=False,
        )


class GrayBandTracker:
    """Thread-safe telemetry tracker for uncertainty-band external scorer calls."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._total_checks = 0
        self._gray_band_hits = 0
        self._scorer_errors = 0

    def record(self, *, in_gray_band: bool, errored: bool = False) -> None:
        with self._lock:
            self._total_checks += 1
            if in_gray_band:
                self._gray_band_hits += 1
            if errored:
                self._scorer_errors += 1

    @property
    def total_checks(self) -> int:
        with self._lock:
            return self._total_checks

    @property
    def gray_band_hits(self) -> int:
        with self._lock:
            return self._gray_band_hits

    @property
    def scorer_errors(self) -> int:
        with self._lock:
            return self._scorer_errors

    @property
    def gray_band_rate(self) -> float:
        with self._lock:
            if self._total_checks == 0:
                return 0.0
            return self._gray_band_hits / self._total_checks

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            rate = (self._gray_band_hits / self._total_checks) if self._total_checks else 0.0
            return {
                "total_checks": self._total_checks,
                "gray_band_hits": self._gray_band_hits,
                "gray_band_rate": round(rate, 6),
                "scorer_errors": self._scorer_errors,
            }
