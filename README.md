# Firebreak

A self-hosted authorization gateway for AI support agents issuing USD Stripe refunds.

A trusted backend sets the charge, expiry, agent and amount. The agent submits an opaque grant ID, stable request ID and integer cents. A durable reservation checks the grant, daily allowance, unresolved exposure and continuous burst budget before any provider action. An ambiguous result retains its reservation. Operators can revoke future authority and reconcile an existing refund by verifying its receipt.

**Start with the [architecture and mathematics](docs/ARCHITECTURE.md), [version comparisons](ARCHITECTURE_COMPARISONS.md) or [investor brief](docs/INVESTOR.md).** [Desktop preview](docs/img/site.png) · [Mobile preview](docs/img/mobile.png)

## Run the new website locally

Use Python 3.13 and Node 22. From the repository root, use a clean virtual environment, install the isolated runtime and build the browser assets.

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r deploy/requirements.txt
(cd frontend && npm ci && npm run build)
.venv/bin/python -m backend.local_site
```

Open [the site](http://127.0.0.1:18396/), [integration guide](http://127.0.0.1:18396/guide) or [sales inbox](http://127.0.0.1:18396/console). The launcher binds to loopback, creates an owner-only inbox credential under `.local-site/` on first run and reuses that private local database. No application is forwarded externally. Do not use this launcher for public deployment.

## Integrate a gateway

Use separate processes, origins, tokens and volumes for gateway and website. The gateway needs an issuer, operators, authorized agent identities, spending limits and a test-mode provider key. [Deployment runbook](deploy/README.md) · [Python SDK](docs/INTEGRATION.md) · [Traffic sizing](docs/SIZING.md). Use `deploy/Dockerfile` and `backend.gateway:app`. The repository root Dockerfile, Railway configuration and legacy `backend.main` belong to the previous submitted system and are excluded from this release. The new runtime ignores the old .env file, memory credentials, workspaces, rules and databases. Never import past prompt matches as authority.

## Evidence and release status

- [Research audit](docs/EVIDENCE.md) and [source register](docs/research-index.json)
- [Paired accounting benchmarks](docs/ACCOUNTING.md), [state exploration](experiments/model_check.py), [traffic experiments](experiments/flow.py)
- Offline ranking studies [T1](docs/TRIAGE.md), [T2](docs/TRIAGE_V2.md) and [neural text judge](docs/TEXT_JUDGE.md)
- [Current engineering checkpoint](docs/PROGRESS.md) and [validation commands](docs/SETUP_NOTES.md)

This branch is a local release candidate for evaluation. All payment exercises use isolated fixtures. The public form supports a proposed paid pilot and operator follow-up. No customer revenue, live payment validation, independent security review, compliance certification or public launch is claimed.
