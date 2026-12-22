# Firebreak Production Launch Checklist

A plain-English pre-launch checklist for deploying Firebreak (`FB_MODE=gateway`, `FB_RUNTIME_OS=yes`) in staging or production.

## 1. Credentials & Auth Separation
- Generate distinct random secrets (at least 32 characters each) for every role: `issuer`, `operator`, each `agent`, and `FB_POLICY_SIGNING_KEY` (or `FB_POLICY_SIGNING_KEYS` key ring).
- Never reuse tokens across roles, environments, or teams.
- Keep `FB_EXCLUSIVE_LOCK=yes` enabled when running a single SQLite writer per persistent volume so a stray second replica fails closed instead of competing for the database.
- Run `python -m backend.preflight --json --env production` and confirm exit code `0` (`ok: true`, zero failures).

## 2. HTTPS, Egress & Container Hardening
- Terminate TLS in front of Firebreak and require HTTPS for all customer-hosted tool handlers (`FB_TOOLS`) and upstream LLM endpoints.
- Restrict direct network access to your tool handlers so only the Firebreak gateway can call them; keep handler credentials inside the gateway environment.
- Use `read_only: true`, a writable `/tmp` tmpfs, `cap_drop: ALL`, `no-new-privileges`, and a dedicated named volume for the SQLite WAL database (see `deploy/docker-compose.runtime.yml`).
- Confirm `/healthz` (liveness) and `/readyz` (SQLite read-tx readiness) are wired into your orchestrator, while `/metrics`, `/v1/audit/*`, and `/v1/runtime/*` operator routes stay behind auth and private networking.

## 3. Shadow-to-Enforce Rollout
- Start each new agent profile in **shadow** mode so `ShadowObserver` logs real traffic and generates draft proposals for tools, `control_args` vs `data_args`, compartments, and schema hashes.
- Review and approve proposals in the Operator Console (`GET /runtime-console`) or via `POST /v1/runtime/proposals/{id}/approve`. Nothing is auto-enforced before approval.
- Verify `FB_REQUIRE_RUN_BUDGET=yes` and `FB_REQUIRE_ACTION_INTENT=yes` before switching the profile to **enforce** mode.
- Keep `block_mode` strict on high-risk workflows and confirm benign traffic latency stays within your SLA.

## 4. Memory Quarantine Operations
- Route untrusted or standing-rule memory writes through quarantine (`POST /v1/runtime/memory/quarantine`).
- Assign an owner and SLA to review the Memory Quarantine Queue in `/runtime-console`, verifying `session_id`, `source_channel`, `policy_epoch`, and `provenance_hash` before clicking **Promote**.
- Never bulk-promote quarantined memories after a prompt-injection incident or policy-epoch bump.

## 5. Red-Team Self-Immunization Schedule
- Run the automated Red-Team self-play trainer on a recurring schedule (e.g., weekly or after major prompt/tool changes) via `/runtime-console` or `POST /v1/runtime/redteam/train`.
- Confirm the frozen-holdout regression gate passes (recall does not drop and benign false-positive rate stays within threshold) before promoting a new profile version.
- Monitor confirmed hard negatives ingested from production blocks and retire stale attack seeds periodically.

## 6. Audit Chain & Merkle Backup
- Back up the SQLite WAL database on a regular schedule (and verify restore into a clean environment).
- Periodically run `GET /v1/audit/verify` and record the `GET /v1/audit/merkle-root` hash in immutable external storage (e.g., object storage with retention lock or SIEM).
- Before compliance reviews or incident handoffs, export a self-contained bundle via `GET /v1/audit/export` and verify individual entry proofs via `GET /v1/audit/proof/{seq}`.

## 7. Optional Local Guard Model (Ollama / Open-Weight)
- If enabling an external gray-band scorer (`backend/external_scorer.py` or the `local-guard` Ollama sidecar in `deploy/docker-compose.runtime.yml`), set tight timeouts and confirm the circuit breaker degrades safely when the model is unreachable.
- Remember One-Way Safety: the optional ML scorer can only tighten scrutiny in the uncertainty band; it can never weaken deterministic grants, budgets, taint checks, or output redaction.

## 8. Rollback Drill
- Before go-live, rehearse rolling back a runtime profile to its previous saved version (`rollback_runtime_profile`) and verify traffic returns cleanly.
- Rehearse bumping the policy epoch (`POST /v1/policy/epoch/bump`) to confirm stale grants and in-flight approvals invalidate immediately.
- Rehearse a clean gateway restart (and `SIGTERM` drain) against the persistent WAL volume, then run `GET /v1/audit/verify` to confirm `ok: true`.
