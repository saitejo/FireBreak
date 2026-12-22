"""Tests for A35 domain-separated SHA-256 Merkle audit proofs."""

import hashlib
import math

import pytest

from backend.merkle import (
    build_inclusion_proof,
    build_merkle_root,
    verify_inclusion_proof,
)


def _hashes(n: int) -> list[str]:
    return [hashlib.sha256(f"ev-{i}".encode()).hexdigest() for i in range(n)]


@pytest.mark.parametrize("n", [1, 2, 3, 7, 16, 1024])
def test_merkle_inclusion_proof_roundtrip_and_log_size(n: int):
    items = _hashes(n)
    root = build_merkle_root(items)
    for idx in (0, n // 2, n - 1):
        proof = build_inclusion_proof(items, idx)
        assert proof["root"] == root
        assert len(proof["steps"]) <= math.ceil(math.log2(max(n, 2)))
        assert verify_inclusion_proof(items[idx], root, proof["steps"]) is True


def test_merkle_rejects_tampered_leaf_sibling_and_root():
    items = _hashes(16)
    proof = build_inclusion_proof(items, 5)
    assert verify_inclusion_proof("0" * 64, proof["root"], proof["steps"]) is False
    assert verify_inclusion_proof(items[5], "f" * 64, proof["steps"]) is False
    bad_steps = [dict(s) for s in proof["steps"]]
    bad_steps[0]["hash"] = "a" * 64
    assert verify_inclusion_proof(items[5], proof["root"], bad_steps) is False


def test_merkle_empty_and_bounds():
    empty_root = build_merkle_root([])
    assert len(empty_root) == 64
    with pytest.raises(IndexError):
        build_inclusion_proof([], 0)
    with pytest.raises(IndexError):
        build_inclusion_proof(_hashes(4), 4)
