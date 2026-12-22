"""Domain-separated SHA-256 Merkle tree for O(log N) audit proofs (A35).

Uses RFC 6962-style domain separation (0x00 for leaves, 0x01 for internal nodes)
to prevent second-preimage attacks when sealing historical Firebreak audit blocks.
"""

from __future__ import annotations

import hashlib
from typing import Any


def leaf_hash(entry_hash: str) -> str:
    """Compute domain-separated leaf digest from an audit row's ``entry_hash``."""
    return hashlib.sha256(b"\x00" + entry_hash.encode("utf-8")).hexdigest()


def _parent_hash(left: str, right: str) -> str:
    return hashlib.sha256(b"\x01" + left.encode("utf-8") + right.encode("utf-8")).hexdigest()


def build_merkle_root(entry_hashes: list[str]) -> str:
    """Compute the Merkle root for an ordered list of audit entry hashes."""
    if not entry_hashes:
        return hashlib.sha256(b"\x00EMPTY").hexdigest()
    level = [leaf_hash(h) for h in entry_hashes]
    while len(level) > 1:
        nxt: list[str] = []
        for i in range(0, len(level), 2):
            left = level[i]
            right = level[i + 1] if i + 1 < len(level) else left
            nxt.append(_parent_hash(left, right))
        level = nxt
    return level[0]


def build_inclusion_proof(entry_hashes: list[str], index: int) -> dict[str, Any]:
    """Generate an O(log N) inclusion proof for ``entry_hashes[index]``."""
    if not entry_hashes or index < 0 or index >= len(entry_hashes):
        raise IndexError("entry index out of range")
    level = [leaf_hash(h) for h in entry_hashes]
    idx = index
    steps: list[dict[str, str]] = []
    while len(level) > 1:
        if idx % 2 == 0:
            sib = level[idx + 1] if idx + 1 < len(level) else level[idx]
            steps.append({"side": "right", "hash": sib})
        else:
            steps.append({"side": "left", "hash": level[idx - 1]})
        nxt: list[str] = []
        for i in range(0, len(level), 2):
            left = level[i]
            right = level[i + 1] if i + 1 < len(level) else left
            nxt.append(_parent_hash(left, right))
        level = nxt
        idx //= 2
    return {
        "index": index,
        "count": len(entry_hashes),
        "entry_hash": entry_hashes[index],
        "root": level[0],
        "steps": steps,
    }


def verify_inclusion_proof(entry_hash: str, root: str, steps: list[dict[str, str]]) -> bool:
    """Verify an O(log N) Merkle inclusion proof without scanning the full log."""
    cur = leaf_hash(entry_hash)
    for step in steps:
        side = step.get("side")
        sib = step.get("hash")
        if not isinstance(sib, str) or side not in ("left", "right"):
            return False
        cur = _parent_hash(sib, cur) if side == "left" else _parent_hash(cur, sib)
    return cur == root
