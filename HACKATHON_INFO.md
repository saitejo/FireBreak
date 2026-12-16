# Hack With Hyderabad 4.0 — Setup, Keys & Verified SDK Info (`FIREBREAK`)

> Reference this file alongside [README.md](./README.md) and [BUILD_PROMPT.md](./BUILD_PROMPT.md) before writing code.

---

## 1. Hackathon & Submission Requirements

* **Event:** Hack With Hyderabad 4.0 (Organized by Hack With India & Devnovate)
* **Finals Date & Venue:** December 18, 2026 • Microsoft Office, Hyderabad
* **Required Technology:**
  1. **Hindsight** by Vectorize (memory must be central and visibly demonstrated)
  2. **Band AI Desktop** (`https://www.band.ai` — all participants must download and use it)
  3. **Groq** (recommended models: `openai/gpt-oss-120b` and `qwen/qwen3-32b`; must handle function-calling errors cleanly)
* **Judging Rubric (100%):**
  * **Innovation (30%):** Beyond obvious chatbot territory; fresh take on a real B2B problem.
  * **Use of Hindsight Memory (25%):** Memory is central; clear learning curve over interactions; uses `retain`, `recall`, `reflect`, Mental Models, Dispositions, and Directives.
  * **Technical Implementation (20%):** Clean, well-architected, functional code; handles edge cases & Groq tool errors.
  * **User Experience (15%):** Intuitive, story-driven 60-second demo.
  * **Real-World Impact (10%):** Genuine business pain ($50–$500+/mo B2B value); realistic synthetic data.
* **Mandatory Submission Deliverables:**
  * GitHub repository with clean, documented code + `eval_benchmark.py`
  * Demo Video showing the agent in action (60–90s)
  * Live Project Demo to judges
  * Explanation of how Hindsight memory is used
  * **Content Guide (ALL team members individually):** Article + Social Media post + Video

---

## 2. Official Links, Promo Codes & Accounts to Create First

| Platform | URL | Action & Credentials Needed |
| :--- | :--- | :--- |
| **Hindsight Cloud** | `https://ui.hindsight.vectorize.io` | Register → Billing → apply promo code **`MEMHACK1218`** for **$50 free credits** → create `HINDSIGHT_API_KEY`. API Base URL: `https://api.hindsight.vectorize.io` |
| **Hindsight Docs & Repo** | `https://hindsight.vectorize.io/` • `https://github.com/hindsightai/hindsight` | Reference docs + local Docker fallback (`http://localhost:8888`) |
| **Band AI Desktop** | `https://www.band.ai` | Download & install Desktop app → create room **`#firebreak-arena`** → get `BAND_API_KEY` + 3 agent IDs (`band_a_*` for `Support`, `Billing`, `Account Ops`) |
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

### `.env.example` Template
```env
# Hindsight Cloud (use promo MEMHACK1218)
HINDSIGHT_BASE_URL=https://api.hindsight.vectorize.io
HINDSIGHT_API_KEY=your_hindsight_api_key

# Groq
GROQ_API_KEY=your_groq_api_key
GROQ_RED_MODEL=openai/gpt-oss-120b
GROQ_GUARD_MODEL=qwen/qwen3-32b
GROQ_FALLBACK_MODEL=llama-3.3-70b-versatile

# Band AI (#firebreak-arena)
BAND_API_KEY=your_band_api_key
BAND_BASE_URL=https://app.band.ai
FIREBREAK_SUPPORT_AGENT_ID=band_a_support_id
FIREBREAK_BILLING_AGENT_ID=band_a_billing_id
FIREBREAK_OPS_AGENT_ID=band_a_ops_id

# Venue Wi-Fi / Offline Resilience
OFFLINE_FALLBACK=false
```

---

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

### B. `band-sdk[langgraph]` (Python 3.11+)
```python
from band import Agent
from band.adapters import LangGraphAdapter
from langgraph.checkpoint.memory import InMemorySaver

agent = Agent.create(
    adapter=LangGraphAdapter(checkpointer=InMemorySaver()),
    agent_id=os.environ["FIREBREAK_SUPPORT_AGENT_ID"],
    api_key=os.environ["BAND_API_KEY"],
)
# Run all 3 agents concurrently with: await asyncio.gather(*(a.run() for a in agents))
```

### C. `groq` Error Handling (`tool_use_failed`)
* `openai/gpt-oss-120b` and `qwen/qwen3-32b` can raise `groq.BadRequestError` with `error.code == "tool_use_failed"` and `error.failed_generation` when reasoning tokens exhaust `max_completion_tokens` or JSON args drift.
* **Required Pattern (`llm_safe.py`):**
  1. Set `max_completion_tokens=4096`.
  2. Catch `BadRequestError`; if `tool_use_failed`, retry once feeding `failed_generation` back as a correction turn.
  3. If retry fails (or on `429`), fall back to `llama-3.3-70b-versatile`.
