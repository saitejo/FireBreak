# SEAL+CARL Artifact Evaluation Guide

This directory contains the camera-ready manuscript and figure generator for **Firebreak (`SEAL+CARL`)** on branch `work_best`:

- `SEAL_paper.md` — full Markdown manuscript with Mermaid diagrams and exact tables.
- `SEAL_paper.tex` — IEEEtran LaTeX manuscript.
- `references.bib` — primary BibTeX bibliography (2024–Dec 2026 agent security + distributed systems & cross-dimensional foundations).
- `generate_figures.py` — zero-dependency Python generator producing crisp vector SVGs from verified JSON files in `docs/`.
- `figures/` — generated SVGs (`fig1_blasius_pohlhausen.svg`, `fig2_carl_salami_fatigue.svg`, `fig3_spectral_r0_outbreaks.svg`, `fig4_mcp_replay.svg`).

## One-Command Reproduction

From the repository root:

```bash
chmod +x scripts/reproduce_all.sh
./scripts/reproduce_all.sh
```

Expected runtime: ~45–90 seconds on a modern laptop CPU (pure Python stdlib + NumPy, no GPU required).

## Theorem / Result → Script → Artifact → Figure Mapping

| Claim / Section | Script / Test | JSON Artifact | Figure |
| --- | --- | --- | --- |
| T0–T10 bounded abstract-model check | `experiments/seal_formal_verify.py` | `docs/seal-formal-verify.json` | — |
| Compartment non-interference & utility | `experiments/seal_oracle.py` | `docs/seal-oracle.json` | — |
| Low-SNR CARL ML, conformal & fatigue | `experiments/carl_ml_bench.py` | `docs/carl-ml-bench.json` | `fig2_carl_salami_fatigue.svg` |
| Blasius vs Pohlhausen DT-CBF & Shannon bits | `experiments/bl_cbf_sim.py` | `docs/bl-cbf-sim.json` | `fig1_blasius_pohlhausen.svg` |
| Spectral $R_0$, Kelly-GRAPA & proofreading | `experiments/epidemic_kelly_lab.py` | `docs/epidemic-kelly.json` | `fig3_spectral_r0_outbreaks.svg` |
| Live `/mcp` AgentDojo+MCPTox replay | `experiments/agentdojo_mcp_replay.py` | `docs/agentdojo-mcp-replay.json` | `fig4_mcp_replay.svg` |
| 750-op real-code differential fuzzing | `backend/tests/test_gateway_fuzz.py` | — | — |
| Real-TCP multi-process E2E & `SIGKILL` | `backend/tests/test_production_e2e.py` | — | — |
| 200-req read & write TCP soak tests | `experiments/prod_soak_test.py` | `docs/prod-soak.json`, `docs/prod-soak-writes.json` | — |

## Honest Scope Notes

- `experiments/seal_formal_verify.py` is a **bounded abstract-model checker**, not a full Lean/Coq refinement proof of SQLite/Python.
- `experiments/seal_vs_sota_bench.py` is a **qualitative architectural capability matrix** (external systems like CaMeL/FIDES were not executed directly; they complement SEAL on intra-LLM variable dataflow).
- Real-TCP soak tests run on loopback (`127.0.0.1`) with separate `uvicorn` and handler OS subprocesses over on-disk SQLite WAL.
