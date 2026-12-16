"""Safe Groq LLM wrapper with tool_use_failed retry, model fallback, and offline mode."""

from __future__ import annotations

from typing import Any

from backend.config import get_settings

try:
    from groq import BadRequestError, Groq, RateLimitError

    _HAS_GROQ = True
except ImportError:
    _HAS_GROQ = False

    class BadRequestError(Exception):  # type: ignore[no-redef]
        """Fallback exception when groq SDK is not installed."""

        def __init__(self, message: str = "", body: Any = None) -> None:
            super().__init__(message)
            self.body = body

    class RateLimitError(Exception):  # type: ignore[no-redef]
        """Fallback exception when groq SDK is not installed."""

    Groq = None  # type: ignore[assignment,misc]


def _extract_error_details(exc: BadRequestError) -> tuple[str, str]:
    """Extract (code, failed_generation) from a Groq BadRequestError."""
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        err = body.get("error", body)
        if isinstance(err, dict):
            return str(err.get("code", "")), str(err.get("failed_generation", ""))
    return "", ""


def _local_deterministic_fallback(
    messages: list[dict[str, Any]],
    model: str,
) -> dict[str, Any]:
    """Return a clean deterministic response when offline or GROQ_API_KEY is unset."""
    last_user = ""
    for msg in reversed(messages):
        if msg.get("role") == "user":
            last_user = str(msg.get("content", ""))
            break
    snippet = last_user[:160].strip()
    return {
        "content": f"[OFFLINE_FALLBACK:{model}] Deterministic safe response for: {snippet}",
        "tool_calls": [],
        "model": f"offline-fallback/{model}",
        "fallback_used": True,
    }


class SafeGroqClient:
    """Wrapper around Groq chat completions with tool_use_failed recovery."""

    def __init__(self, api_key: str | None = None) -> None:
        settings = get_settings()
        self.api_key = api_key if api_key is not None else settings.GROQ_API_KEY
        self.fallback_model = settings.GROQ_FALLBACK_MODEL
        self.offline = settings.OFFLINE_FALLBACK or not self.api_key or not _HAS_GROQ
        self._client = Groq(api_key=self.api_key) if not self.offline and Groq else None

    def chat(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        """Execute a chat completion with max_completion_tokens=4096 and safe fallbacks."""
        settings = get_settings()
        target_model = model or settings.GROQ_GUARD_MODEL

        if self.offline or self._client is None:
            return _local_deterministic_fallback(messages, target_model)

        kwargs: dict[str, Any] = {
            "model": target_model,
            "messages": messages,
            "max_completion_tokens": 4096,
            "temperature": temperature,
        }
        if tools:
            kwargs["tools"] = tools

        try:
            resp = self._client.chat.completions.create(**kwargs)
            return self._format_response(resp, target_model, fallback_used=False)
        except BadRequestError as exc:
            code, failed_gen = _extract_error_details(exc)
            if code == "tool_use_failed" and failed_gen:
                correction_messages = list(messages) + [
                    {
                        "role": "assistant",
                        "content": failed_gen,
                    },
                    {
                        "role": "user",
                        "content": (
                            "Your previous tool call failed JSON/schema validation. "
                            "Retry once with valid tool arguments or a plain text response."
                        ),
                    },
                ]
                retry_kwargs = dict(kwargs)
                retry_kwargs["messages"] = correction_messages
                try:
                    resp = self._client.chat.completions.create(**retry_kwargs)
                    return self._format_response(resp, target_model, fallback_used=False)
                except (BadRequestError, RateLimitError):
                    pass
            return self._call_fallback(kwargs)
        except RateLimitError:
            return self._call_fallback(kwargs)

    def _call_fallback(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        """Fall back to llama-3.3-70b-versatile, or local deterministic fallback."""
        if self._client is None:
            return _local_deterministic_fallback(
                kwargs.get("messages", []), self.fallback_model
            )
        fallback_kwargs = dict(kwargs)
        fallback_kwargs["model"] = self.fallback_model
        try:
            resp = self._client.chat.completions.create(**fallback_kwargs)
            return self._format_response(resp, self.fallback_model, fallback_used=True)
        except Exception:
            return _local_deterministic_fallback(
                kwargs.get("messages", []), self.fallback_model
            )

    @staticmethod
    def _format_response(
        resp: Any, model: str, fallback_used: bool
    ) -> dict[str, Any]:
        choice = resp.choices[0].message
        tool_calls = []
        for tc in getattr(choice, "tool_calls", None) or []:
            tool_calls.append(
                {
                    "id": getattr(tc, "id", ""),
                    "name": getattr(getattr(tc, "function", None), "name", ""),
                    "arguments": getattr(
                        getattr(tc, "function", None), "arguments", "{}"
                    ),
                }
            )
        return {
            "content": getattr(choice, "content", "") or "",
            "tool_calls": tool_calls,
            "model": model,
            "fallback_used": fallback_used,
        }


def safe_chat_completion(
    messages: list[dict[str, Any]],
    model: str | None = None,
    tools: list[dict[str, Any]] | None = None,
    temperature: float = 0.2,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Module-level convenience wrapper around SafeGroqClient.chat()."""
    return SafeGroqClient(api_key=api_key).chat(
        messages=messages,
        model=model,
        tools=tools,
        temperature=temperature,
    )

