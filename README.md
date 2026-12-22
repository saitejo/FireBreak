# Firebreak

A self-hosted gateway that controls what AI agents can do together. A trusted backend approves exact tool arguments. Agents share a workflow budget for reads, private data, writes and external actions. Operators can review a send after a private read, stop an entire run or verify an uncertain outcome without resending it.

A trusted issuer can link delegated runs under one parent, and assign a durable [business intent ID](docs/INTENTS.md) to prevent duplicate reservations across replacement grants. New deployments should test both mandatory budget and mandatory intent modes on isolated data before rollout.

Use customer-operated HTTPS handlers for tools such as email, record retrieval, file sharing and ticket updates. A separate optional adapter supports bounded USD Stripe refunds. Protect every route to the underlying provider. Firebreak only controls traffic it mediates.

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

Use separate processes, origins, tokens and volumes for gateway and website. Configure a trusted issuer, operator, authorized agents and registered handlers. Set `FB_REQUIRE_RUN_BUDGET=yes` to require shared exposure limits before issuing any tool grant. [General tool protocol](docs/TOOLS.md) · [Workflow budgets](docs/RUN_SDK.md) · [Offline pilot assessment](docs/PILOT.md). [Deployment runbook](deploy/README.md) · [Optional refund SDK](docs/INTEGRATION.md) · [Traffic sizing](docs/SIZING.md). Use `deploy/Dockerfile` and `backend.gateway:app`. The repository root Dockerfile, Railway configuration and legacy `backend.main` belong to the previous submitted system and are excluded from this release. The new runtime ignores the old .env file, memory credentials, workspaces, rules and databases. Never import past prompt matches as authority.

## Evidence and release status

- [Multi-agent differential tests](docs/DIFFERENTIAL.md), [shared exposure proof](docs/EXPOSURE_ORACLE.md) and [review staffing](docs/REVIEW_QUEUE.md)
- [Research audit](docs/EVIDENCE.md) and [source register](docs/research-index.json)
- [Paired accounting benchmarks](docs/ACCOUNTING.md), [state exploration](experiments/model_check.py), [traffic experiments](experiments/flow.py)
- Offline ranking studies [T1](docs/TRIAGE.md), [T2](docs/TRIAGE_V2.md) and [neural text judge](docs/TEXT_JUDGE.md)
- [Current engineering checkpoint](docs/PROGRESS.md) and [validation commands](docs/SETUP_NOTES.md)

This branch is a local release candidate for evaluation. All payment exercises use isolated fixtures. The public form supports a proposed paid pilot and operator follow-up. No customer revenue, live payment validation, independent security review, compliance certification or public launch is claimed.
