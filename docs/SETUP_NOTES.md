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

## General tool architecture

Run the network-isolated traces from Project. Requests to synthetic handlers use an in-process transport.

```sh
.venv/bin/python -m experiments.general_tools
.venv/bin/python -m experiments.action_sequences
.venv/bin/python -m experiments.uncertainty
.venv/bin/python -m experiments.action_recovery
.venv/bin/python -m experiments.run_stop
.venv/bin/python -m experiments.adapter_scope
.venv/bin/python -m experiments.late_timeout
.venv/bin/python -m experiments.run_budget
.venv/bin/python -m experiments.batch_exposure
.venv/bin/python -m experiments.exposure_oracle
.venv/bin/python -m experiments.policy_differential --seed 20261221 --traces 150 --length 50
.venv/bin/python -m experiments.review_queue --seed 20261221 --replications 20 --staff 1 2 4
```

For the exact A15/A16 comparison, expose the same benchmark script to each archived backend. No branch switch is needed. These commands use a fresh directory per snapshot. Repeat for seeds 43 and 44, reversing version order for 43.

```sh
mkdir -p .venv/bench-a15 .venv/bench-a16
git archive 1c9ceb1 backend | tar -x -C .venv/bench-a15
git archive 8d8582a backend | tar -x -C .venv/bench-a16
PYTHONPATH=.venv/bench-a15 .venv/bin/python experiments/budget_scaling.py --seed 42
PYTHONPATH=.venv/bench-a16 .venv/bin/python experiments/budget_scaling.py --seed 42
```

For paired traces that import the experiments package, extract the chosen backend plus a copy of the candidate's experiments directory into one scratch tree. Run Python from that tree with the project's virtual environment. Do not use the current directory's backend by mistake. Check `backend.gateway.__file__` before measurement.

## Delegated workflows and mixed writers

Run against a local checkout with history. The migration harness imports archived source from this branch, so only supply trusted snapshots. It creates private temporary SQLite files. No real provider is involved.

```sh
mkdir -p .venv/bench-a17 .venv/bench-a18
git archive dbd3312 backend | tar -x -C .venv/bench-a17
git archive 3e64ddc backend | tar -x -C .venv/bench-a18
for version in .venv/bench-a17 .venv/bench-a18 .; do
  PYTHONPATH="$version:." .venv/bin/python experiments/delegation.py
  PYTHONPATH="$version:." .venv/bin/python experiments/delegation_scaling.py --sizes 2 128 --repetitions 3 --seed 42
done
.venv/bin/python -m experiments.delegation_migration .venv/bench-a17
for candidate in .venv/bench-a18 .; do
  for prior in .venv/bench-a17 .venv/bench-a18; do
    PYTHONPATH="$candidate:." .venv/bin/python experiments/writer_upgrade.py "$prior"
  done
done
```

The A17 reference treats the two children as independent runs. In A18 and A19 they are linked at creation. All three receive the same action arguments and local caps. The later mixed-writer study counts ledger reservations, grant issues and approvals. It does not attempt remote effects.

## A20 business action identity

```sh
mkdir -p .venv/bench-a19
git archive 40e0df4 backend | tar -x -C .venv/bench-a19
PYTHONPATH=.venv/bench-a19:. .venv/bin/python experiments/intent_trace.py
.venv/bin/python -m experiments.intent_trace
.venv/bin/python -m experiments.writer_upgrade .venv/bench-a19
.venv/bin/python -m pytest -q backend/tests/test_intent*.py
```

All effect traces use isolated databases and synthetic handlers. Duplicate counts are handler POSTs above the number of distinct intended business actions. The identifier is provided only on versions supporting it.

## A21–A23 contention and startup profiles

Run sequentially on an otherwise idle machine. These commands archive the exact predecessor and use identical harnesses. They do not change the checkout.

```sh
mkdir -p .venv/bench-a20 .venv/bench-a21 .venv/bench-a22
git archive 711866a backend | tar -x -C .venv/bench-a20
git archive 61401e6 backend | tar -x -C .venv/bench-a21
git archive 59196ac backend | tar -x -C .venv/bench-a22
.venv/bin/python experiments/paired_contention.py --baseline .venv/bench-a20 --candidate .venv/bench-a21
.venv/bin/python experiments/paired_contention.py --baseline .venv/bench-a21 --candidate .venv/bench-a22
.venv/bin/python experiments/startup_pair.py --baseline .venv/bench-a22 --candidate .
.venv/bin/python experiments/paired_contention.py --baseline .venv/bench-a22 --candidate .
.venv/bin/python -m experiments.startup_integrity --archive .venv/bench-a22
.venv/bin/python experiments/paired_contention.py --baseline .venv/bench-a19 --candidate . --first-seed 101
```

The last command uses the archived A19 backend from the previous section. To reproduce A23 after later work, replace the current candidate with an archive of the A23 backend. Use its root as PYTHONPATH for the integrity script. On twelve samples per burst the nearest-rank p95 is the largest elapsed time. The reported statistic is the median across nine such bursts per size. Measuring sustained traffic and multiple hosts would require separate workloads.
