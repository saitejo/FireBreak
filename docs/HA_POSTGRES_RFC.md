# RFC: PostgreSQL Multi-Host HA Migration Path for Firebreak

- **Status:** Draft (post-A31 single-writer `flock` baseline)
- **Scope:** Preserving every A0–A32 ACID, fencing, compartment, CARL, BL-CBF, Shannon bit-budget, kinetic proofreading, and hash-chained audit invariant across multiple gateway replicas.

## 1. Why Single-Node SQLite Stops at One Host
Firebreak A31 uses `SQLite WAL` + `BEGIN IMMEDIATE` + an exclusive POSIX `flock` lease (`FB_EXCLUSIVE_LOCK=yes`) on `<db>.lock`. This guarantees linearizable single-writer semantics on one host with sub-millisecond reservations (`0.66–0.70 ms` median at 100k ops), but does not provide active-active failover across multiple hosts or availability zones.

## 2. Transaction & Isolation Mapping

| SQLite Mechanism | PostgreSQL Equivalent |
|---|---|
| `BEGIN IMMEDIATE` | `BEGIN ISOLATION LEVEL READ COMMITTED` + explicit `SELECT ... FOR UPDATE` on `(workspace, root_run_id)` **or** `SERIALIZABLE` with retry on `40001` |
| `flock(<db>.lock)` single-writer lease | Advisory lock `pg_advisory_xact_lock(hashtext(workspace))` per-workspace (eliminates cross-tenant contention) |
| `aXX_fence` column + `BEFORE INSERT` trigger | Schema version table + `BEFORE INSERT` trigger rejecting rows where `NEW.schema_ver < current_ver` |
| `json_each(...)` compartment checks | `JSONB` + `jsonb_array_elements_text(...)` with GIN index on `compartments` |

## 3. Core Table & Constraint Mapping

- **`action_runs(workspace, run_id, parent_run_id, root_run_id, limits_json, used_json, stopped)`**:
  - `PRIMARY KEY (workspace, run_id)`
  - Lock root run row first (`SELECT ... FROM action_runs WHERE workspace=$1 AND run_id=$2 FOR UPDATE`) to enforce a deterministic lock ordering and eliminate deadlocks across parent/child budget trees.
- **`action_grants(workspace, grant_id, run_id, ..., proofread_stages, proofread_progress, bits_per_call)`**:
  - `PRIMARY KEY (workspace, grant_id)`
  - Partial unique index on `(workspace, intent_id) WHERE intent_id IS NOT NULL` enforces at-most-once intent issuance across concurrent issuers.
- **`action_operations(workspace, operation_id, grant_id, request_id, status, ...)`**:
  - `UNIQUE (workspace, request_id)` guarantees idempotent replay.
- **`action_risk_state(workspace, run_id, mode, re_low, re_high, in_boundary, wealth, fatigue, step_count, score_sum, score_sq_sum, max_bits, bits_used)`**:
  - `PRIMARY KEY (workspace, run_id)` — locked with `FOR UPDATE` alongside root `action_runs` inside `reserve(...)` so Pohlhausen DT-CBF, Kelly-GRAPA, and Shannon `bits_used` stay strictly atomic.
- **`policy_rules(workspace, rule_id, key_id, signature, status, ...)`**:
  - `PRIMARY KEY (workspace, rule_id)`; signing-key ring (`FB_POLICY_SIGNING_KEYS`) remains in external KMS/secret manager.
- **`action_events(workspace, seq, prev_hash, entry_hash, ...)`**:
  - `seq BIGSERIAL` **per-workspace** sequence (or locked tail row `SELECT entry_hash FROM action_events WHERE workspace=$1 ORDER BY seq DESC LIMIT 1 FOR UPDATE`). Do **not** use a global `BIGSERIAL` without locking, because concurrent commits could race the `prev_hash` chain order.
- **`action_audit_checkpoints(workspace, seq, entry_hash, checkpoint_mac)`**:
  - `PRIMARY KEY (workspace)`; updated periodically by a background checkpoint worker holding the workspace advisory lock.

## 4. Cutover & Rollback Plan
1. Dual-read verification in shadow mode against a logical snapshot exported via `GET /v1/audit/export`.
2. Verify `entry_hash` chain head and `policy_epoch` match identically before switching traffic.
3. Keep SQLite volume read-only for 24h rollback safety; roll forward using the same `aXX_fence` writer-version trigger contract.
