# Isolated Firebreak deployment

Build from Project using `docker build -f deploy/Dockerfile -t firebreak-gateway:local .`. The image defaults to site mode and runs as UID/GID 10001 with one worker. Provide a separate persistent volume at `/data` for each installation, owned by 10001:10001 with mode 0700. Mounted volumes can override image permissions.

## Website

Set `FB_MODE=site` and inject a unique random `FB_INBOX_TOKEN` through your secret manager. The token protects the sales inbox at `/console` and is required for readiness. The public form stores applications in the local inbox. Do not configure gateway or Stripe credentials on the site. Define retention and delete expired applications and backups. The console lists the newest 100 entries.

## Tools-only gateway

Set `FB_MODE=gateway`, `FB_WORKSPACE`, `FB_ISSUER_TOKEN`, `FB_OPERATOR_TOKEN`, `FB_AGENTS` and `FB_TOOLS`. Agents is a JSON mapping of agent IDs to distinct bearer tokens. Tools maps tool names to `url`, `token`, `effect` and `version`. Use unique random ASCII secrets of 32–256 characters for each role, agent and handler. Tool URLs must be fixed HTTPS destinations on port 443. Effects are `read`, `private_read`, `write` and `external`. See [tool integration](../docs/TOOLS.md) for examples and the handler protocol.

The trusted backend owns the issuer token and independently approves exact arguments. Each agent has only its scoped token. The operator token belongs to authorized reviewers. Handler tokens stay in the gateway and the corresponding customer service. Restrict network egress to approved handler endpoints and prevent agents from reaching the underlying providers directly. Protect the operator console at a trusted ingress.

## Hybrid gateway

Add `FB_REFUND_AGENTS`, `FB_STRIPE_KEY` and `FB_DAILY_LIMIT_CENTS` to the tools configuration to enable the specialized refund adapter. Optional `FB_BURST_CENTS` and `FB_UNRESOLVED_LIMIT_CENTS` default to the daily limit. Burst must be positive and no greater than the daily limit. Use restricted Stripe credentials for charge reads, refund creation and refund reads. A live key requires `FB_ALLOW_LIVE=yes`; use test mode for preflight. In hybrid mode use a separate JSON identity map in `FB_REFUND_AGENTS`, with distinct names and credentials from `FB_AGENTS`. A refund-only gateway uses `FB_AGENTS` and omits both `FB_TOOLS` and `FB_REFUND_AGENTS`. Never mix test and live keys in one database. Never change the workspace ID to reset limits.

## Run and verify

Supply secrets through protected platform configuration. For local testing, use a protected environment file outside the repository and bind only to loopback.

```sh
docker run --rm --name firebreak-test -p 127.0.0.1:8000:8000 \
  --env-file /secure/path/firebreak-site.env \
  --mount type=volume,source=firebreak-site-data,target=/data \
  firebreak-gateway:local
curl --fail http://127.0.0.1:8000/ready
```

Configure TLS at ingress. The container disables proxy-header trust. Apply request size and rate limits at the edge, prevent API caching and use trusted proxy handling if needed. Keep each deployment on one SQLite volume and one worker. Do not scale this installation across replicas.

`/health` indicates liveness. `/ready` checks the applicable database and site assets and inbox configuration. It makes no provider request. Verify readiness, load `/guide` and authenticate at `/console`. For a tool gateway, issue a test grant, exercise the handler, verify replay and mismatched-argument rejection, and test a private read followed by an external action. Confirm the operator can approve the exact next call and that another private read invalidates the approval. Check a simulated lost receipt through the handler's GET lookup. For hybrid mode, test a bounded Stripe test refund, over-limit rejection and reconciliation.

## Operator workflow

The console shows registered tools, grants, unresolved operations and audit events. Review the original arguments from the trusted issuer before approving an external call. Check the run, generation, used-call count, version and destination. Approvals are short-lived and cover one call. Revoke a grant to prevent future reservations. **Stop run** permanently closes admissions for all general tool grants in the run, including future grants. Work already admitted can complete. Refund grants remain separate.

For a pending or unknown action, check the original handler using the operation ID. Enter the original arguments in **Verify handler receipt**. The gateway checks the binding and queries the handler with GET. Only a matching completed receipt resolves the operation. This does not resend the action or restore a call. If lookup fails, investigate provider records and leave the operation unresolved. Do not retry with a new request ID. Refund reconciliation uses a verified Stripe refund ID.

## Backup and risk controls

Back up each volume consistently using SQLite backup or stop the service before copying. Protect and test backups. Record the image digest and configuration version before upgrades. Check schema compatibility before rollback. Stop admissions before restoring and reconcile all provider activity since the backup before reopening. Never replay uncertain operations automatically.

Drain admissions before changing credentials, handler versions or limits. A new refund flow bucket starts full when first created. See [capacity sizing](../docs/SIZING.md) and [accounting](../docs/ACCOUNTING.md). A lower cap cannot undo prior reservations.

Monitor 503 responses, denials, unresolved counts and age, disk capacity and clock skew. Centralized monitoring and alert delivery are external responsibilities. The gateway relies on correct effect classification, trusted issuance, secure handlers and network isolation. It cannot observe bypasses, undo dispatched actions or guarantee provider-side idempotency. Protect ledger files and backups as sensitive data.


### Upgrading to separate identities

Before switching an existing hybrid installation to A12, stop admission and inventory grants and unresolved operations in both ledgers. Keep historic finance identities in the refund mapping if receipts still depend on them. Rotate credentials and use fresh, separate tool identities. Retire old grants before resuming. Never distribute both agent credentials into one untrusted context. A refund does not participate in general run stops or reviews. Downgrading to a binary that ignores identity separation or stop records could reopen authority.

### Shared workflow limits

For new tool deployments set `FB_REQUIRE_RUN_BUDGET=yes`. Without it, legacy unbudgeted grants remain possible. Provision the four immutable caps through [the trusted issuer SDK](../docs/RUN_SDK.md) before issuance. Validate units independently and use the same unit within each effect. Legacy grants and reservations migrate as one unit each. Drain older batch workflows before changing a unit definition. Mandatory mode denies new admissions on existing unbudgeted runs. Existing receipt recovery is still available.

Before enabling A16, take a consistent backup and allow startup time for the full ledger scan. Investigate any mismatch against issuer and handler records. Do not delete counters to clear an error. Moving to software that ignores weighted units or run limits can restore spent authority.

### A19 deployment for delegated runs

1. Disable new admissions and stop grant issuers. Wait for all active handlers to finish and account for pending and unknown operations. Shut down every gateway worker attached to the volume. Do not perform a rolling upgrade with a shared SQLite file.
2. Take and verify a consistent backup. Test the migration on an isolated copy. Budget enough time for full-history checks under a SQLite write lock. A17 runs migrate to independent roots. Never relink a live run or transfer sensitive context to a new independent root.
3. Start one A19 gateway on the upgraded volume. Configure mandatory budgets for new workflows. Confirm readiness, issuer identity, operator access, parent and child balances, privacy generation and unresolved operations before admitting traffic.
4. Inventory old processes even when readiness succeeds. The writer epoch blocks older operation and audit inserts, but older binaries can still read state and may appear healthy. Reconcile any uncertain effects through a current worker. Revoking or stopping future work cannot recall a prior admission.
5. Do not downgrade a migrated database. If recovery is necessary, disable admissions and preserve the latest ledger. Reconcile the period since backup with issuer and handler records before restoring authority. Restoring a stale snapshot can erase parent stops, reviews or charges.

The new `parent_run_id` parameter establishes one immutable level of delegation, limited to 128 lifetime children per root. A child stop never returns its consumed capacity. Refer to the [issuer API](../docs/RUN_SDK.md) and [architecture](../docs/ARCHITECTURE.md) before choosing independent contexts.

### A20 intent rollout

- Inventory every write and externally visible handler. Assign an authoritative business occurrence ID before distributing grants. Preserve one ID across retries and agent reassignment. Require single-use grants for these actions. Update the issuer SDK and the code that persists business records before switching on enforcement.
- Drain old workers and take an offline backup. The new writer epoch rejects pre-A20 mutation SQL. Inspect unkeyed pending, unknown and completed work with the business owner before creating any replacement grant. An existing operation cannot be safely matched by argument equality. Do not assign a new ID to retry an unverified action.
- Set `FB_REQUIRE_ACTION_INTENT=yes` for the general action gateway. This stores a durable flag in the actions database at startup. Turning the environment variable off later cannot relax the policy, even for an earlier A20 worker attached to that volume. Verify on an isolated copy before opting in. Preexisting unkeyed writes and external actions cannot make new reservations. Scoped replay and reconciliation still work. The optional Stripe adapter is separate.
- Without opt-in, explicit IDs are protected but unkeyed actions remain possible. The one-way policy applies to the entire actions database. Keep one workspace per volume. Avoid manual deletion, replay of old snapshots or mixed versions. Retain the operation log and plan disk growth. See [intent guarantees](../docs/INTENTS.md).

## Enable Full Runtime Protection (`FB_RUNTIME_OS=yes`)

Set `FB_RUNTIME_OS=yes` in `gateway` mode to enable the drop-in OpenAI/Anthropic proxy (`/v1/chat/completions`, `/v1/messages`), pre-LLM domain/injection filtering, field-level taint isolation, output leak redaction/blocking, shadow auto-discovery, memory quarantine, and Red-Team self-immunization alongside the existing tool ledger.

- `FB_RUNTIME_OS=yes` (default `no`): enables `/v1/runtime/*`, `/v1/chat/completions`, and `/v1/messages`. Can start standalone without `FB_TOOLS` for Day-1 shadow-mode onboarding.
- `FB_LLM_MAX_BODY_BYTES=262144` (range `8192`–`1048576`): applies only to LLM proxy and `/v1/runtime/*` routes; `/v1/actions`, `/v1/refunds`, and `/mcp` remain strictly capped at `8192` bytes.
- `FB_LLM_UPSTREAM_URL` / `FB_ANTHROPIC_UPSTREAM_URL`: HTTPS upstream endpoints required in production (no placeholder hosts).
- `FB_LLM_UPSTREAM_API_KEY` / `FB_ANTHROPIC_UPSTREAM_API_KEY`: distinct upstream provider keys (never reuse `FB_OPERATOR_TOKEN`, `FB_ISSUER_TOKEN`, or `FB_AGENT_TOKEN`).
- `FB_EXTERNAL_SCORER_URL` (optional): gray-band external guard endpoint (HTTPS in production, or loopback for local Ollama/vLLM).
- `FB_CANARY_SECRET` (optional): HMAC secret for per-turn system-prompt leak canaries.

Run `python -m backend.preflight --json --env production` before starting traffic to validate credentials, TLS endpoints, SQLite `json_each`/WAL settings, and body limits.
