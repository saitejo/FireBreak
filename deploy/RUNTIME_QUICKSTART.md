# Firebreak Runtime OS — 60-Second Quickstart

Run Firebreak's end-to-end AI agent security platform locally with one Docker Compose command.

## 1. Export role-separated credentials

```bash
export FB_OPERATOR_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export FB_ISSUER_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export AGENT_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export FB_AGENTS="{\"agent\":\"$AGENT_TOKEN\"}"
export FB_LLM_UPSTREAM_API_KEY="sk-your-openai-key"
```

## 2. Start Firebreak

```bash
docker compose -f deploy/docker-compose.runtime.yml up --build
```

Verify readiness:

```bash
curl -s http://127.0.0.1:8000/readyz
```

Open the Runtime Console at `http://127.0.0.1:8000/runtime-console`.

## 3. Drop-in 1-line client configuration

- **OpenAI:** `base_url="http://127.0.0.1:8000/v1"`, `api_key=AGENT_TOKEN`, header `X-Firebreak-Profile: support`
- **Anthropic:** `base_url="http://127.0.0.1:8000"`, `api_key=AGENT_TOKEN`, header `X-Firebreak-Profile: support`
- **MCP JSON-RPC:** `POST http://127.0.0.1:8000/mcp` with `Authorization: Bearer $AGENT_TOKEN`

## 4. Shadow Auto-Discovery -> Approve -> Enforce

1. Create a profile in `shadow` mode via `POST /v1/runtime/profiles` (with `mode: "shadow"`).
2. Send normal traffic through `/v1/chat/completions` or `/v1/messages`.
3. Inspect inferred tool roles, compartments, and schema hashes at `GET /v1/runtime/proposals`.
4. Approve reviewed proposals via `POST /v1/runtime/proposals/{id}/approve`.
5. Switch the profile to `enforce` mode to activate Stage 0–4 protection.

## 5. Red-Team Self-Immunization

Trigger a regression-gated self-play cycle (absorbing confirmed hard negatives):

```bash
curl -X POST http://127.0.0.1:8000/v1/runtime/redteam/train \
  -H "Authorization: Bearer $FB_OPERATOR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"profile_id":"support","rounds":3}'
```

## 6. Optional local open-weight gray-band model (Ollama)

```bash
export FB_EXTERNAL_SCORER_URL="http://ollama-guard:11434/v1/chat/completions"
docker compose -f deploy/docker-compose.runtime.yml --profile local-guard up --build
```
