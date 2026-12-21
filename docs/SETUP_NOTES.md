# Local validation

Run from the project root on the dedicated branch. The website and gateway deployment instructions are in [deploy](../deploy/README.md). Use the production lock for the isolated service. The older backend test suite also needs the legacy development dependencies listed in the root requirements file.

```sh
.venv/bin/python -m pip install -r requirements.txt -r experiments/requirements.txt ruff
(cd frontend && npm ci && npm run build && npm run lint)
.venv/bin/ruff check backend sdk experiments verify_release.py eval_benchmark.py --select E,F,W,B --ignore E501,B905
HINDSIGHT_API_KEY='' GROQ_API_KEY='' BAND_API_KEY='' ALERT_WEBHOOK_URL='' OPENBLAS_NUM_THREADS=1 .venv/bin/python -m pytest -q
.venv/bin/python verify_release.py
```

The release check requires installed Chrome and loopback access. It launches temporary services, supplies random local credentials, blocks provider traffic, tests a real local application create/read/delete cycle and revocation, then closes both services. To capture screenshots set `SCREENSHOT_DIR=docs/img`. All browsers and services use generated test data. Do not point the tests at external systems.

## Reproduce experiments

```sh
.venv/bin/python eval_benchmark.py
.venv/bin/python -m experiments.model_check
.venv/bin/python -m experiments.flow
.venv/bin/python -m experiments.sizing --daily 24000 --unresolved-limit 24000
.venv/bin/python -m experiments.recovery
.venv/bin/python -m experiments.accounting --repeats 40
.venv/bin/python -m experiments.triage
.venv/bin/python -m experiments.triage_v2
OPENBLAS_NUM_THREADS=1 .venv/bin/python -m experiments.text_judge
```

The first command measures the old offline content and tool policy corpus. It cannot measure provider execution. The accounting command in the current checkout includes later ledger changes. For A1 replication, extract the original implementation from this branch without changing branches.

```sh
mkdir -p .venv/bench-a1
git archive 49c22d6 backend/__init__.py backend/ledger.py experiments/accounting.py | tar -x -C .venv/bench-a1
(cd .venv/bench-a1 && ../bin/python -m experiments.accounting --repeats 40)
```

The local SQLite journal contains identifiers and sensitive business information. Use disposable databases for tests, including restoration drills. The provider fault suite never uses real credentials. Test key validation in the application is a configuration check, not evidence of connectivity or permissions.
