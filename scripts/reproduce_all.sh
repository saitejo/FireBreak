#!/usr/bin/env bash
set -euo pipefail

# One-command Artifact Evaluation reproduction script for SEAL+CARL (Firebreak)
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PY="${PYTHON:-.venv/bin/python}"
PYTEST="${PYTEST:-.venv/bin/pytest}"

echo "[1/8] Running bounded abstract-model checker (T0-T10)..."
"$PY" -m experiments.seal_formal_verify

echo "[2/8] Running SEAL compartment non-interference & utility oracle..."
"$PY" -m experiments.seal_oracle

echo "[3/8] Running hardened low-SNR CARL ML & conformal benchmark..."
"$PY" -m experiments.carl_ml_bench

echo "[4/8] Running Blasius/Pohlhausen boundary-layer DT-CBF simulation..."
"$PY" -m experiments.bl_cbf_sim

echo "[5/8] Running epidemiology, Kelly-GRAPA & kinetic proofreading lab..."
"$PY" -m experiments.epidemic_kelly_lab

echo "[6/8] Running live /mcp AgentDojo + MCPTox replay benchmark..."
"$PY" -m experiments.agentdojo_mcp_replay

echo "[7/8] Regenerating publication SVG figures..."
"$PY" paper/generate_figures.py

echo "[8/8] Running full pytest verification suite..."
"$PYTEST" -q

echo "Done. All verified JSON artifacts are in docs/ and vector SVGs are in paper/figures/."
