"""Drop-in runtime client & agent loop SDK for Firebreak's end-to-end platform.

Pure Python stdlib + ``httpx`` (zero ``numpy`` dependency).
Keep ``operator_token`` strictly in trusted backend processes; never expose
operator credentials inside agent runtimes.
"""
from __future__ import annotations

import json
from typing import Any, Callable

import httpx

from .refunds import GatewayError, _origin


def _build_default_headers(
    profile_id: str,
    run_id: str | None = None,
    upstream_api_key: str | None = None,
) -> dict[str, str]:
    headers = {"X-Firebreak-Profile": profile_id}
    if run_id is not None:
        headers["X-Firebreak-Run-Id"] = run_id
    if upstream_api_key is not None:
        headers["X-Upstream-Authorization"] = f"Bearer {upstream_api_key}"
    return headers


def openai_dropin_config(
    gateway_url: str,
    agent_token: str,
    profile_id: str,
    run_id: str | None = None,
    upstream_api_key: str | None = None,
) -> dict[str, Any]:
    """Return kwargs ready to pass directly into ``openai.OpenAI(**cfg)``."""
    origin = _origin(gateway_url)
    return {
        "base_url": f"{origin}/v1",
        "api_key": agent_token,
        "default_headers": _build_default_headers(profile_id, run_id, upstream_api_key),
    }


def anthropic_dropin_config(
    gateway_url: str,
    agent_token: str,
    profile_id: str,
    run_id: str | None = None,
    upstream_api_key: str | None = None,
) -> dict[str, Any]:
    """Return kwargs ready to pass directly into ``anthropic.Anthropic(**cfg)``."""
    origin = _origin(gateway_url)
    return {
        "base_url": origin,
        "api_key": agent_token,
        "default_headers": _build_default_headers(profile_id, run_id, upstream_api_key),
    }


class FirebreakRuntimeClient:
    """Role-separated HTTP client for Firebreak's runtime protection & proxy APIs."""

    def __init__(
        self,
        base_url: str,
        *,
        agent_token: str | None = None,
        operator_token: str | None = None,
        timeout: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ):
        self.base_url = _origin(base_url)
        self._agent_token = agent_token
        self._operator_token = operator_token
        self._http = httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            transport=transport,
            follow_redirects=False,
            trust_env=False,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> FirebreakRuntimeClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _auth_headers(self, role: str, extra: dict[str, str] | None = None) -> dict[str, str]:
        token = self._operator_token if role == "operator" else self._agent_token
        if not token:
            raise ValueError(f"{role}_token is required for this call")
        headers = {"Authorization": f"Bearer {token}"}
        if extra:
            headers.update(extra)
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        role: str,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        headers = self._auth_headers(role, extra_headers)
        try:
            resp = self._http.request(method, path, headers=headers, json=json_body, params=params)
        except httpx.HTTPError as exc:
            raise GatewayError(f"Runtime gateway request failed: {type(exc).__name__}") from None
        if not 200 <= resp.status_code < 300:
            raise GatewayError(f"Runtime gateway returned HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError:
            raise GatewayError("Invalid runtime gateway JSON response") from None
        if not isinstance(data, dict):
            raise GatewayError("Expected JSON object response from runtime gateway")
        return data

    # --- Operator methods ---

    def create_profile(
        self,
        profile_id: str,
        name: str,
        system_prompt: str,
        *,
        mode: str = "enforce",
        tool_schemas: list[dict[str, Any]] | None = None,
        allowed_examples: list[str] | None = None,
        blocked_examples: list[str] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "profile_id": profile_id,
            "name": name,
            "system_prompt": system_prompt,
            "mode": mode,
        }
        if tool_schemas is not None:
            body["tool_schemas"] = tool_schemas
        if allowed_examples is not None:
            body["allowed_examples"] = allowed_examples
        if blocked_examples is not None:
            body["blocked_examples"] = blocked_examples
        return self._request("POST", "/v1/runtime/profiles", role="operator", json_body=body)

    def list_profiles(self) -> dict[str, Any]:
        return self._request("GET", "/v1/runtime/profiles", role="operator")

    def get_profile(self, profile_id: str) -> dict[str, Any]:
        return self._request("GET", f"/v1/runtime/profiles/{profile_id}", role="operator")

    def rollback_profile(self, profile_id: str, target_version: str) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/v1/runtime/profiles/{profile_id}/rollback",
            role="operator",
            json_body={"target_version": target_version},
        )

    def list_proposals(self, status: str | None = None) -> dict[str, Any]:
        params = {"status": status} if status is not None else None
        return self._request("GET", "/v1/runtime/proposals", role="operator", params=params)

    def approve_proposal(self, proposal_id: str, approver: str = "operator") -> dict[str, Any]:
        return self._request(
            "POST",
            f"/v1/runtime/proposals/{proposal_id}/approve",
            role="operator",
            json_body={"approver": approver},
        )

    def list_quarantined_memories(self, status: str | None = None) -> dict[str, Any]:
        params = {"status": status} if status is not None else None
        return self._request("GET", "/v1/runtime/memory/quarantine", role="operator", params=params)

    def promote_memory(self, memory_id: str, approver: str = "operator") -> dict[str, Any]:
        return self._request(
            "POST",
            f"/v1/runtime/memory/{memory_id}/promote",
            role="operator",
            json_body={"approver": approver},
        )

    def run_redteam_training(
        self,
        profile_id: str,
        *,
        attack_seeds: list[str] | None = None,
        benign_holdout: list[str] | None = None,
        attack_holdout: list[str] | None = None,
        rounds: int = 3,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"profile_id": profile_id, "rounds": rounds}
        if attack_seeds is not None:
            body["attack_seeds"] = attack_seeds
        if benign_holdout is not None:
            body["benign_holdout"] = benign_holdout
        if attack_holdout is not None:
            body["attack_holdout"] = attack_holdout
        return self._request("POST", "/v1/runtime/redteam/train", role="operator", json_body=body)

    def telemetry(self) -> dict[str, Any]:
        return self._request("GET", "/v1/runtime/telemetry", role="operator")

    # --- Agent methods ---

    def chat_completions(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str = "gpt-4o-mini",
        profile_id: str = "default",
        run_id: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        stream: bool = False,
        block_mode: str | None = None,
        allowed_tools: list[str] | None = None,
    ) -> dict[str, Any]:
        extra: dict[str, str] = {"X-Firebreak-Profile": profile_id}
        if run_id is not None:
            extra["X-Firebreak-Run-Id"] = run_id
        if block_mode is not None:
            extra["X-Firebreak-Mode"] = block_mode
        if allowed_tools is not None:
            extra["X-Firebreak-Allowed-Tools"] = ",".join(allowed_tools)
        body: dict[str, Any] = {"model": model, "messages": messages, "stream": stream}
        if tools is not None:
            body["tools"] = tools
        return self._request("POST", "/v1/chat/completions", role="agent", json_body=body, extra_headers=extra)

    def anthropic_messages(
        self,
        messages: list[dict[str, Any]],
        *,
        system: str = "",
        model: str = "claude-3-5-sonnet",
        profile_id: str = "default",
        run_id: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 1024,
        block_mode: str | None = None,
    ) -> dict[str, Any]:
        extra: dict[str, str] = {"X-Firebreak-Profile": profile_id}
        if run_id is not None:
            extra["X-Firebreak-Run-Id"] = run_id
        if block_mode is not None:
            extra["X-Firebreak-Mode"] = block_mode
        body: dict[str, Any] = {
            "model": model,
            "system": system,
            "messages": messages,
            "max_tokens": max_tokens,
        }
        if tools is not None:
            body["tools"] = tools
        return self._request("POST", "/v1/messages", role="agent", json_body=body, extra_headers=extra)

    def ingest_untrusted(
        self,
        run_id: str,
        text: str,
        *,
        source: str = "external",
        confidentiality: str = "PUBLIC",
        compartments: list[str] | tuple[str, ...] | None = None,
        schema_fields: list[str] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "run_id": run_id,
            "text": text,
            "source": source,
            "confidentiality": confidentiality,
            "compartments": list(compartments) if compartments else [],
        }
        if schema_fields is not None:
            body["schema_fields"] = schema_fields
        return self._request("POST", "/v1/runtime/untrusted", role="agent", json_body=body)

    def propose_memory(
        self,
        memory_id: str,
        run_id: str,
        session_id: str,
        content: str,
        *,
        source_channel: str = "USER_INPUT",
    ) -> dict[str, Any]:
        body = {
            "memory_id": memory_id,
            "run_id": run_id,
            "session_id": session_id,
            "content": content,
            "source_channel": source_channel,
        }
        return self._request("POST", "/v1/runtime/memory/propose", role="agent", json_body=body)


class FirebreakAgentLoop:
    """High-level safe tool-calling loop over Firebreak's drop-in runtime proxy."""

    def __init__(
        self,
        runtime_client: FirebreakRuntimeClient,
        action_client: Any = None,
        *,
        profile_id: str = "default",
    ):
        self.runtime = runtime_client
        self.actions = action_client
        self.profile_id = profile_id

    def run_turn(
        self,
        run_id: str,
        user_message: str,
        *,
        tool_executor: Callable[[str, dict[str, Any]], Any] | None = None,
        tools: list[dict[str, Any]] | None = None,
        model: str = "gpt-4o-mini",
        max_steps: int = 4,
    ) -> dict[str, Any]:
        """Run one user turn with automatic untrusted tool-result ingestion."""
        messages: list[dict[str, Any]] = [{"role": "user", "content": user_message}]
        executed_tools: list[dict[str, Any]] = []
        last_response: dict[str, Any] = {}

        for _ in range(max_steps):
            last_response = self.runtime.chat_completions(
                messages,
                model=model,
                profile_id=self.profile_id,
                run_id=run_id,
                tools=tools,
            )
            choices = last_response.get("choices") or []
            if not choices:
                break
            msg = choices[0].get("message") or {}
            messages.append(msg)
            tool_calls = msg.get("tool_calls") or []
            if not tool_calls or tool_executor is None:
                break

            for tc in tool_calls:
                fn = tc.get("function") or {}
                name = fn.get("name", "")
                raw_args = fn.get("arguments", "{}")
                if isinstance(raw_args, str):
                    try:
                        parsed_args = json.loads(raw_args)
                    except ValueError:
                        parsed_args = {}
                elif isinstance(raw_args, dict):
                    parsed_args = raw_args
                else:
                    parsed_args = {}

                result = tool_executor(name, parsed_args)
                result_text = result if isinstance(result, str) else json.dumps(result, default=str)
                ingested = self.runtime.ingest_untrusted(
                    run_id,
                    result_text,
                    source=f"tool:{name}",
                )
                wrapped = ingested.get("wrapped_text") or ingested.get("content") or result_text
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id", ""),
                    "content": wrapped,
                })
                executed_tools.append({"tool": name, "arguments": parsed_args, "ingested": ingested})

        return {
            "run_id": run_id,
            "response": last_response,
            "executed_tools": executed_tools,
            "messages": messages,
        }
