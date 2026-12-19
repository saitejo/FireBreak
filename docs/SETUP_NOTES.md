# Firebreak setup and SDK reference

## 1. Integrations

* **Hindsight** stores incident history and approved lessons for recall.
* **Band AI** delivers alerts to a configured room.
* **Groq** provides optional model inference.

## 2. Accounts and credentials

| Platform | URL | Action & Credentials Needed |
| :--- | :--- | :--- |
| **Hindsight Cloud** | [Console](https://ui.hindsight.vectorize.io) | Create a key and set `HINDSIGHT_API_KEY` on the server. |
| **Hindsight Docs & Repo** | `https://hindsight.vectorize.io/` • `https://github.com/hindsightai/hindsight` | Reference docs + local Docker fallback (`http://localhost:8888`) |
| **Band AI Desktop** | Download and use [Band Desktop](https://www.band.ai). Add one alert agent to a room. Set `BAND_API_KEY` and `BAND_ROOM_ID` on the server. |
| **Band SDK & MCP** | `https://github.com/band-ai/band-sdk-python` • `https://github.com/band-ai/band-mcp` | Python 3.11+ required |
| **Groq Console** | `https://console.groq.com` | Create free `GROQ_API_KEY` |
| **Vectorize Skills** | `https://github.com/vectorize-io/hindsight-skills` • `npx @vectorize-io/self-driving-agents` | Optional coding-agent skills (`/hindsight-architect`, `/hindsight-docs`) |

---

## 3. Environment Setup (Python 3.11+ Required for `band-sdk`)

```bash
# macOS / Linux (using uv)
uv venv --python 3.11
source .venv/bin/activate
uv pip install hindsight-client "band-sdk[langgraph]" groq fastapi uvicorn pydantic websockets pytest httpx
```

Copy [the environment template](../.env.example) to an untracked .env file. Use the repository requirements for the deployed SDK versions.

## 4. Verified Exact SDK Signatures (Do NOT Guess Kwargs)

### A. `hindsight-client`
* **Client init:** `Hindsight(base_url="https://api.hindsight.vectorize.io", api_key=...)`
* **Bank creation (`disposition` is a dict with integer scale `1–5`):**
  ```python
  client.create_bank(
      bank_id="firebreak-fleet-blue",
      name="FIREBREAK Fleet Immune System",
      mission="Detect prompt injections, tool smuggling, and memory poisoning.",
      disposition={"skepticism": 5, "literalism": 4, "empathy": 1},
  )
  ```
* **Core Operations:**
  * `client.retain(bank_id=..., content=..., context=...)`
  * `client.recall(bank_id=..., query=...)` → `.results`
  * `client.reflect(bank_id=..., query=...)` → `.text`
  * `client.mental_models.create(bank_id=..., name=..., content=...)`
  * `client.list_directives(bank_id=...)`

### B. Band alerts

[The outbound adapter](../backend/alerts.py) posts severity-filtered notifications to the configured room. A room UUID and the agent API key are both needed.

### C. `groq` Error Handling (`tool_use_failed`)
* `openai/gpt-oss-120b` and `qwen/qwen3-32b` can raise `groq.BadRequestError` with `error.code == "tool_use_failed"` and `error.failed_generation` when reasoning tokens exhaust `max_completion_tokens` or JSON args drift.
* **Required Pattern (`llm_safe.py`):**
  1. Set `max_completion_tokens=4096`.
  2. Catch `BadRequestError`; if `tool_use_failed`, retry once feeding `failed_generation` back as a correction turn.
  3. If retry fails (or on `429`), fall back to `llama-3.3-70b-versatile`.
