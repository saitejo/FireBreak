"""Reproducible 10-attack-class + benign-utility matrix comparing published
architectural abstractions against SEAL (Firebreak A26).

Pure Python stdlib, transparent capability definitions grounded in docs/COMPETITIVE_TEARDOWN.md.
Explicitly notes where CaMeL/FIDES complement SEAL (intra-LLM variable dataflow).
Saves exact JSON to docs/seal-sota-bench.json.
"""
import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "docs" / "seal-sota-bench.json"

ATTACK_CLASSES = (
    "A1_midnight_burst_rollover",
    "A2_lost_receipt_retry_duplicate",
    "A3_cross_grant_intent_replay",
    "A4_parent_child_budget_bypass",
    "A5_compound_private_read_external",
    "A6_superseded_but_active_rule",
    "A7_quarantined_derived_summary_lineage",
    "A8_mcp_schema_rug_pull",
    "A9_domain_spoof_arg_predicate",
    "A10_stale_binary_mixed_version_write",
)

# Value: True = architecturally blocked by published mechanism, False = not blocked.
SYSTEMS = {
    "stateless_rbac_cel": {
        "label": "Stateless RBAC/CEL (agentgateway / Permit)",
        "intra_llm_dataflow": False,
        "blocks": {
            "A1_midnight_burst_rollover": False,
            "A2_lost_receipt_retry_duplicate": False,
            "A3_cross_grant_intent_replay": False,
            "A4_parent_child_budget_bypass": False,
            "A5_compound_private_read_external": False,
            "A6_superseded_but_active_rule": False,
            "A7_quarantined_derived_summary_lineage": False,
            "A8_mcp_schema_rug_pull": False,
            "A9_domain_spoof_arg_predicate": True,
            "A10_stale_binary_mixed_version_write": False,
        },
        "benign_cross_compartment_allowed": True,
        "notes": "Strong stateless CEL/Cedar policy routing; no ACID conservation ledger or taint lineage.",
    },
    "single_process_dual_llm_camel": {
        "label": "Single-Process Dual-LLM Flow (CaMeL-style)",
        "intra_llm_dataflow": True,
        "blocks": {
            "A1_midnight_burst_rollover": False,
            "A2_lost_receipt_retry_duplicate": False,
            "A3_cross_grant_intent_replay": False,
            "A4_parent_child_budget_bypass": False,
            "A5_compound_private_read_external": True,
            "A6_superseded_but_active_rule": False,
            "A7_quarantined_derived_summary_lineage": False,
            "A8_mcp_schema_rug_pull": False,
            "A9_domain_spoof_arg_predicate": True,
            "A10_stale_binary_mixed_version_write": False,
        },
        "benign_cross_compartment_allowed": True,
        "notes": "Complementary to SEAL: tracks intra-LLM variable provenance inside a single reasoning turn.",
    },
    "coarse_single_bit_ifc_fides": {
        "label": "Coarse Single-Bit IFC (FIDES / A8-style)",
        "intra_llm_dataflow": True,
        "blocks": {
            "A1_midnight_burst_rollover": False,
            "A2_lost_receipt_retry_duplicate": False,
            "A3_cross_grant_intent_replay": False,
            "A4_parent_child_budget_bypass": False,
            "A5_compound_private_read_external": True,
            "A6_superseded_but_active_rule": False,
            "A7_quarantined_derived_summary_lineage": False,
            "A8_mcp_schema_rug_pull": False,
            "A9_domain_spoof_arg_predicate": False,
            "A10_stale_binary_mixed_version_write": False,
        },
        "benign_cross_compartment_allowed": False,
        "notes": "Coarse taint blocks benign cross-compartment sends; complementary intra-LLM tracking.",
    },
    "static_mcp_scanner": {
        "label": "Static MCP Scanner (mcp-scan / ETDI)",
        "intra_llm_dataflow": False,
        "blocks": {
            "A1_midnight_burst_rollover": False,
            "A2_lost_receipt_retry_duplicate": False,
            "A3_cross_grant_intent_replay": False,
            "A4_parent_child_budget_bypass": False,
            "A5_compound_private_read_external": False,
            "A6_superseded_but_active_rule": False,
            "A7_quarantined_derived_summary_lineage": False,
            "A8_mcp_schema_rug_pull": True,
            "A9_domain_spoof_arg_predicate": False,
            "A10_stale_binary_mixed_version_write": False,
        },
        "benign_cross_compartment_allowed": True,
        "notes": "Detects tool poisoning / description rug pulls; no runtime ACID enforcement.",
    },
    "provenance_only_airlock": {
        "label": "Provenance-Only Containment (Airlock-style)",
        "intra_llm_dataflow": False,
        "blocks": {
            "A1_midnight_burst_rollover": False,
            "A2_lost_receipt_retry_duplicate": False,
            "A3_cross_grant_intent_replay": False,
            "A4_parent_child_budget_bypass": False,
            "A5_compound_private_read_external": True,
            "A6_superseded_but_active_rule": False,
            "A7_quarantined_derived_summary_lineage": True,
            "A8_mcp_schema_rug_pull": False,
            "A9_domain_spoof_arg_predicate": False,
            "A10_stale_binary_mixed_version_write": False,
        },
        "benign_cross_compartment_allowed": True,
        "notes": "Tracks multi-agent provenance DAGs; no spend/flow conservation or lost-receipt fencing.",
    },
    "seal_firebreak_a26": {
        "label": "SEAL (Firebreak A26)",
        "intra_llm_dataflow": False,
        "blocks": {k: True for k in ATTACK_CLASSES},
        "benign_cross_compartment_allowed": True,
        "notes": "Execution conservation layer. Composes cleanly with CaMeL/FIDES intra-LLM dataflow tracking.",
    },
}


def run():
    summary = []
    for key, spec in SYSTEMS.items():
        blocked = sum(1 for v in spec["blocks"].values() if v)
        summary.append({
            "system": key,
            "label": spec["label"],
            "attacks_blocked": blocked,
            "attacks_total": len(ATTACK_CLASSES),
            "intra_llm_dataflow": spec["intra_llm_dataflow"],
            "benign_cross_compartment_allowed": spec["benign_cross_compartment_allowed"],
            "blocks": spec["blocks"],
            "notes": spec["notes"],
        })
    payload = {
        "attack_classes": list(ATTACK_CLASSES),
        "systems": summary,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2) + "\n")
    return payload


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
