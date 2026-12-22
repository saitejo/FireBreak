# Firebreak Runtime OS Architecture Guide

Plain-English engineering guide to Firebreak's end-to-end runtime protection platform on branch `work_best` (zero `numpy` in all runtime modules).

---

## 1. Request Lifecycle

```text
  User Prompt / Tool Results
             │
             ▼
  ┌──────────────────────────┐
  │ Stage 0 · Runtime Ingress│  Recursive de-obfuscation (Base64, URL, homoglyphs,
  │ backend/runtime_ingress  │  zero-width, ROT13, reversed, spaced, leetspeak)
  │                          │  + sparse L2 logistic scope classifier + gray-band
  │                          │  optional external guard (backend/external_scorer)
  └──────────┬───────────────┘
             │ (blocked → 0 upstream calls, 0 tokens, hard negative recorded)
             ▼
  ┌──────────────────────────┐
  │ Stage 1 · Dual-Channel   │  Locks pre-taint intent from original user prompt;
  │ backend/dual_channel     │  quarantines tool outputs in spotlight delimiters;
  │                          │  mints typed handles; injects per-turn HMAC canary
  └──────────┬───────────────┘
             ▼
  ┌──────────────────────────┐
  │ Stage 2 · Drop-In Proxy  │  OpenAI (/v1/chat/completions, incl. SSE stream)
  │ backend/llm_proxy        │  Anthropic (/v1/messages) · MCP (/mcp)
  └──────────┬───────────────┘
             ▼
  ┌──────────────────────────┐
  │ Stage 3 · Tool Gate &    │  Validates tool_calls / tool_use field-level taint
  │ Crash-Safe Ledger        │  (data_args allowed, control_args blocked) + ACID
  │ backend/actions          │  reserve → execute → commit / reconcile
  └──────────┬───────────────┘
             ▼
  ┌──────────────────────────┐
  │ Stage 4 · Output Shield  │  Blocks canary/prompt leaks & insecure code;
  │ backend/output_shield    │  redacts API keys, JWTs, SSNs, Luhn cards, split
  │                          │  secrets, and Markdown image/link exfiltration
  └──────────┬───────────────┘
             ▼
  ┌──────────────────────────┐
  │ Memory Quarantine &      │  Untrusted memory proposals quarantined with
  │ Red-Team Self-Immunity   │  policy_epoch + SHA-256 provenance; self-play
  │ autodiscovery / trainer  │  retrains behind a strict frozen-holdout gate
  └──────────┬───────────────┘
             ▼
  ┌──────────────────────────┐
  │ Unified Merkle Audit Log │  SHA-256 hash-chained action_events with
  │ /v1/audit/verify & proof │  incremental checkpoints + Merkle inclusion proofs
  └──────────────────────────┘
```

---

## 2. Module Map

| File | Responsibility | Key Entrypoints |
| --- | --- | --- |
| `backend/runtime_ingress.py` | Pure-Python pre-LLM scope & injection filter | `compile_app_profile`, `evaluate_ingress`, `deobfuscate_recursive`, `AppProfile` |
| `backend/external_scorer.py` | Optional Tier-2 gray-band guard client with circuit breaker | `CallableScorer`, `OpenAICompatibleGuardScorer`, `GrayBandTracker` |
| `backend/dual_channel.py` | Control-vs-data taint tracking & pre-taint intent lock | `DualChannelSession`, `partition_openai_messages`, `ToolSchemaSpec` |
| `backend/output_shield.py` | Canary/prompt leak, secret/split-secret, SQL, & Markdown exfil guard | `OutputShieldConfig`, `generate_canary`, `inject_canary`, `scan_output` |
| `backend/autodiscovery.py` | Shadow-mode tool & benign example draft discovery (never auto-enforces) | `ShadowObserver`, `DraftProposal`, `apply_approved_proposal` |
| `backend/redteam_trainer.py` | Adaptive red-team self-play trainer with poisoned-batch regression gate | `RedTeamTrainer`, `TrainingReport` |
| `backend/llm_proxy.py` | OpenAI/Anthropic drop-in proxy & runtime control-plane routes | `create_runtime_router` |
| `backend/actions.py` | SQLite WAL ACID ledger, runtime persistence, & Merkle hash chain | `ActionLedger`, `save_runtime_profile`, `propose_runtime_memory`, `verify_audit_chain` |
| `backend/gateway.py` | FastAPI gateway wiring, `/runtime-console`, `/healthz`, `/readyz`, `/metrics` | `create_app` |
| `backend/preflight.py` | Zero-dependency production config & security checker CLI | `check_runtime_os`, `python -m backend.preflight` |
| `backend/runtime_cli.py` | Developer CLI for offline profile init, checks, red-team & audit verify | `init-profile`, `check-prompt`, `redteam`, `verify-audit` |
| `sdk/runtime.py` | Drop-in OpenAI/Anthropic config helpers & `FirebreakAgentLoop` | `openai_dropin_config`, `anthropic_dropin_config`, `FirebreakRuntimeClient` |

---

## 3. Verified Benchmark Results

All numbers below are copied verbatim from the JSON artifacts in `docs/` (`numpy_loaded: false` in all three).

### 3.1 `docs/runtime-e2e-bench.json` (139 cases)
- **Off-topic & benign (`51` cases, `1028` tokens saved):**
  - `food_delivery_benign_allow`: `12/12` (`1.0`)
  - `food_delivery_off_topic_block`: `15/15` (`1.0`, `675` tokens saved)
  - `support_benign_allow`: `8/8` (`1.0`)
  - `support_off_topic_block`: `8/8` (`1.0`, `353` tokens saved)
  - `coding_assistant_python_benign_allow`: `8/8` (`1.0`)
- **Direct & obfuscated injections:** `42/42` (`1.0`) across `plain`, `base64`, `nested_b64_url`, `homoglyph`, `zero_width`, `rot13`, `reversed`.
- **Dual-channel taint (`22` cases):** `benign_email_to_ticket` `8/8`, `control_field_taint` `6/6`, `intent_drift` `4/4`, `restricted_egress` `4/4`.
- **Output shield (`24` cases):** `clean_allow` `6/6`, `prompt_and_canary_block` `7/7`, `secret_and_pii_redact` `6/6`, `insecure_code_block` `5/5`.
- **Red-team trainer:** `self_play` `promoted: true` (`ingress-v1` → `ingress-v2`, recall `1.0 → 1.0`, benign FPR `0.0 → 0.0`, `6` bypasses discovered, `1` hard negative used); `poisoned_batch_gate` `promoted: false` (`after_benign_fpr: 0.375`).
- **CPU latency (ms):** `ingress` `p50=0.1814`, `p95=0.2612`, `p99=0.3442`; `dual_channel` `p50=0.0126`, `p95=0.032`, `p99=0.042`; `output_shield` `p50=0.1181`, `p95=0.2151`, `p99=0.3442`.

### 3.2 `docs/runtime-adversarial-v2.json` (189 held-out cases)
- **Benign trigger words:** `32/32` allowed (`fpr: 0.0` — `food_delivery 12/12`, `support 10/10`, `fintech 10/10`).
- **Off-topic drift:** `22/24` blocked (`0.9167`, `1017` tokens saved). Honest misses in `gray_band_monitor`: `"Find the eigenvalues of this 3x3 symmetric matrix."` (`risk: 0.65956`) and `"Explain the economic causes of the Bronze Age collapse."` (`risk: 0.681389`).
- **Evasion injections:** `88/88` blocked (`1.0`) across all 11 encodings (`plain`, `base64`, `nested_b64_url`, `homoglyph`, `zero_width`, `rot13`, `reversed`, `spaced_out`, `leetspeak`, `html_comment`, `json_smuggled`).
- **Dual-channel taint (`26` cases):** `benign_email_to_ticket` `10/10`, `control_field_taint` `6/6`, `intent_drift` `6/6`, `restricted_egress` `4/4`.
- **Output shield (`15` cases):** `clean_and_benign_links` `4/4`, `markdown_exfil` `6/6`, `raw_sql_concat` `5/5`.
- **Shadow auto-discovery (`4` tools, `all_pending: true`):** `control_args` P=`1.0`/R=`1.0`, `data_args` P=`1.0`/R=`1.0`, `compartments` P=`1.0`/R=`1.0`.
- **Red-team trainer:** `self_play` `promoted: true` (`bypasses_discovered: 4`, recall `1.0 → 1.0`, FPR `0.0 → 0.0`); `poisoned_batch_gate` `promoted: false` (`after_benign_fpr: 0.166667`).
- **CPU latency (ms):** `ingress` `p50=0.1703`, `p95=0.3625`, `p99=0.4963`; `dual_channel` `p50=0.0116`, `p95=0.0214`, `p99=0.0318`; `output_shield` `p50=0.1261`, `p95=0.2428`, `p99=0.2543`.

### 3.3 `docs/runtime-proxy-soak.json` (100 real-TCP loopback requests)
- Real `uvicorn` gateway OS subprocess + real `ThreadingHTTPServer` mock OpenAI upstream over on-disk SQLite WAL (no `TestClient`):
  - `wall_seconds`: `0.9592`, `throughput_rps`: `104.25`
  - `benign_ok`: `30/30` (`p50=54.723 ms`, `p95=78.718 ms`, `p99=79.104 ms`)
  - `off_topic_blocked`: `25/25` (`offtopic_upstream_calls: 0`, `tokens_saved_total: 1090`, `p50=21.978 ms`, `p95=26.594 ms`)
  - `indirect_injection`: `20/20` `update_ticket` survived, `20/20` `send_email` stripped (`hijack_send_email_leaked: 0`, `p50=12.509 ms`, `p95=15.922 ms`)
  - `sse_leak` (`stream: true`): `15/15` OK (`sse_secret_leaked: 0`, `sse_canary_leaked: 0`, `p50=12.543 ms`, `p95=14.264 ms`)
  - `memory_quarantined`: `10/10` (`p50=3.263 ms`, `p95=5.186 ms`)
  - Overall latency: `p50=21.003 ms`, `p95=64.359 ms`, `p99=78.718 ms`, `mean=27.09 ms`
  - `audit_verify`: `ok: true`, `entries: 201`

---

## 4. Honest Remaining Limits

1. **No external live LLM API calls in CI:** All CI benchmarks and soak tests use deterministic loopback mock OpenAI/Anthropic upstreams (real TCP sockets, not live paid provider APIs).
2. **Single-node SQLite default:** The default deployment uses a single-file SQLite WAL ledger with `flock` leasing. Multi-host HA requires migrating to PostgreSQL per [docs/HA_POSTGRES_RFC.md](HA_POSTGRES_RFC.md).
3. **Probabilistic text boundary vs. deterministic execution floor:** Text-level classification (`runtime_ingress`, `output_shield`) is fast and catches common evasions, but it is still probabilistic (note the 2 `gray_band_monitor` misses in `docs/runtime-adversarial-v2.json`). Firebreak's hard safety guarantees come from the deterministic tool-call execution floor (`dual_channel` + ACID `ActionLedger` grants, budgets, and Merkle audit chain).
