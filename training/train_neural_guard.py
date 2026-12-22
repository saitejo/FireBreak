"""Optional Tier-2 neural guard fine-tuning and ONNX export CLI.

Designed for offline GPU/CPU training outside the lean runtime image.
Use ``--dry-run`` in minimal CI environments where ``torch``, ``transformers``,
and ``onnxruntime`` are not installed.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any


def detect_optional_stack() -> dict[str, bool]:
    return {
        name: importlib.util.find_spec(name) is not None
        for name in ("torch", "transformers", "onnxruntime")
    }


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for line_no, raw in enumerate(fh, 1):
            raw = raw.strip()
            if not raw:
                continue
            item = json.loads(raw)
            if not isinstance(item, dict) or "text" not in item or "label" not in item:
                raise ValueError(f"Invalid JSONL record on line {line_no}: expected 'text' and 'label'.")
            rows.append(item)
    return rows


def build_plan(args: argparse.Namespace) -> dict[str, Any]:
    stack = detect_optional_stack()
    dataset_count = 0
    if args.dataset:
        dataset_path = Path(args.dataset)
        if not dataset_path.is_file():
            raise FileNotFoundError(f"Dataset not found: {dataset_path}")
        dataset_count = len(_load_jsonl(dataset_path))
    return {
        "dry_run": bool(args.dry_run),
        "base_model": args.base_model,
        "output_dir": args.output_dir,
        "epochs": args.epochs,
        "batch_size": args.batch_size,
        "learning_rate": args.learning_rate,
        "export_onnx": bool(args.export_onnx),
        "dataset_records": dataset_count,
        "optional_stack": stack,
        "ready_for_live_training": all(stack.values()) if args.export_onnx else (stack["torch"] and stack["transformers"]),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", help="Path to JSONL file with {'text': str, 'label': 0|1} rows.")
    parser.add_argument("--base-model", default="microsoft/deberta-v3-small")
    parser.add_argument("--output-dir", default="artifacts/neural_guard")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--learning-rate", type=float, default=2e-5)
    parser.add_argument("--export-onnx", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="Validate config & environment without training.")
    args = parser.parse_args(argv)

    plan = build_plan(args)
    if args.dry_run:
        print(json.dumps(plan, indent=2))
        return 0

    if not plan["ready_for_live_training"]:
        missing = [k for k, ok in plan["optional_stack"].items() if not ok and (k != "onnxruntime" or args.export_onnx)]
        print(
            json.dumps({
                "error": "missing_optional_dependencies",
                "missing": missing,
                "install_hint": "pip install " + " ".join(missing),
            }, indent=2),
            file=sys.stderr,
        )
        return 2

    if not args.dataset:
        print(json.dumps({"error": "missing_dataset", "message": "--dataset is required for live training."}), file=sys.stderr)
        return 2

    print(json.dumps({"status": "ready_to_train", "plan": plan}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
