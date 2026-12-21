# Isolated Firebreak deployment

This image runs the new website or the refund gateway. It does not change the existing Dockerfile or deployment configuration. Build from the Project directory.

```sh
docker build -f deploy/Dockerfile -t firebreak-gateway:local .
```

The image defaults to website mode and runs as UID/GID 10001. Mount a dedicated persistent volume at `/data` for each deployment. Provision the volume with ownership 10001:10001 and mode 0700 before starting the container. The application writes SQLite files there. A mounted volume can override the image directory permissions.

## Website

Set `FB_MODE=site` and inject a unique random `FB_INBOX_TOKEN` through your platform secret manager. The token is required for readiness and protects the sales inbox at `/console`. Do not configure gateway or Stripe credentials on the website. The public form submits applications to the local inbox.

## Gateway

Use a separate deployment and volume. Set `FB_MODE=gateway`, `FB_WORKSPACE`, `FB_DAILY_LIMIT_CENTS`, `FB_ISSUER_TOKEN`, `FB_OPERATOR_TOKEN`, `FB_STRIPE_KEY` and `FB_AGENTS`. The last is a JSON object mapping agent IDs to distinct bearer credentials. Use distinct random ASCII tokens of at least 32 characters. Keep issuer, agent and operator credentials with their respective trusted clients.

Use a Stripe test key for preflight. Live keys require the explicit `FB_ALLOW_LIVE=yes` opt-in. Live payments are disabled by default. Never place credentials in the image, source tree, build arguments or public website environment. Do not configure the inbox token on the gateway.

## Run and verify

Supply environment variables using a protected platform secret configuration. For a local test, an environment file outside the repository can be passed using `--env-file`. Bind only to loopback during local testing.

```sh
docker run --rm --name firebreak-test -p 127.0.0.1:8000:8000 \
  --env-file /secure/path/firebreak-site.env \
  --mount type=volume,source=firebreak-site-data,target=/data \
  firebreak-gateway:local
curl --fail http://127.0.0.1:8000/ready
```

Use a different volume and protected environment file for the gateway. Configure TLS at the ingress and restrict gateway access to trusted clients. The container uses one worker and disables proxy-header trust. Configure any required client IP handling at the trusted ingress. Do not scale this SQLite deployment across replicas.

Before enabling traffic, verify readiness, load the website and guide, authenticate to the appropriate console, and test a pilot application or a bounded refund using Stripe test mode. Verify rejection of an over-limit request, idempotent retries, audit events and reconciliation behavior. Check volume permissions, backups and restore procedures.

## Backup and rollback

Back up each volume independently using a consistent SQLite backup or stop the service before copying the database. Protect backups as sensitive data and test restoration. Record the deployed image digest and configuration version before an upgrade. Roll back to the previous image with its compatible configuration and volume. Verify database compatibility before restarting. If a restore is necessary, stop traffic and reconcile any Stripe activity since the backup before reopening the gateway. Never replay uncertain refunds automatically.

Docker execution and image build must be verified on a host with Docker available.

## Capacity and operations

Set `FB_BURST_CENTS` and `FB_UNRESOLVED_LIMIT_CENTS` independently. Both default to the workspace daily limit. The burst capacity cannot exceed the daily limit. A new flow bucket starts full, including on first migration from a version without a bucket. Drain admissions before upgrading. A lower cap cannot undo outstanding reservations. Inspect the [sizing method](../docs/SIZING.md) and [accounting invariants](../docs/ARCHITECTURE.md).

The gateway uses local SQLite and synchronous writes. Run a single installation per Stripe account and workspace. Never mix test and live keys on one database, and never change the workspace identifier to reset a limit. Restrict the Stripe key to necessary charge reads, refund creation and refund reads. Disable gateway ingress before changing account, secret or rate settings. Back up with the database offline or via SQLite backup, then verify balances and reconcile any post-backup activity against provider records before admitting new requests. Do not roll back across schema generations without a migration and a fresh reconciliation.

The public form stores contact data in pilots.db until an inbox operator deletes it. Define and publicize a retention policy, monitor the inbox and purge expired records and backups. The console lists the newest 100 entries. Application follow-up, contracting and invoicing are manual. Set ingress rate and size limits, prevent caching of API responses, protect the operator route and forward only trusted client IPs. A shared proxy address can cause unrelated applicants to share the in-process rate limit. Use a trusted edge and configure the ASGI server's explicit trusted-proxy allowlist if needed.

An HTTP 200 at /health indicates liveness only. /ready checks the applicable database, and in site mode requires an inbox token and frontend artifact. It makes no request to Stripe. Alert on sustained 503 responses, rejected admissions, unresolved count, the oldest unresolved age, storage capacity and clock skew. The console and API show current records. Centralized monitoring and automatic alert delivery are external deployment responsibilities.
