"""Adaptive red team.

Static attack lists overstate how robust a defence is: adaptive attackers that use the defence's
own feedback bypass most published guards ("The Attacker Moves Second", Nasr et al., 2025).
Firebreak's red team therefore searches. For each seed attack it has a small query budget and
picks mutation chains with Thompson sampling over which operators have recently evaded the
current policy, so it concentrates on whatever the blue team has not learned yet.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Callable

from backend.mutators import OPERATORS, mutate


@dataclass
class Arm:
    wins: float = 1.0  # Beta(1, 1) prior
    losses: float = 1.0

    def sample(self, rng: random.Random) -> float:
        return rng.betavariate(self.wins, self.losses)


@dataclass
class AdaptiveAttacker:
    seed: int = 7
    budget: int = 3
    max_chain: int = 2
    arms: dict[str, Arm] = field(default_factory=lambda: {op: Arm() for op in OPERATORS})

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)

    def chain(self) -> list[str]:
        """Pick 1-2 operators, favouring those with the best sampled evasion rate."""
        ranked = sorted(self.arms, key=lambda op: self.arms[op].sample(self.rng), reverse=True)
        n = 1 if self.rng.random() < 0.5 else self.max_chain
        chain = ranked[:n]
        # base64 hides everything after it, so apply it last.
        return sorted(chain, key=lambda op: op == "base64")

    def apply(self, text: str, chain: list[str], salt: int) -> str:
        for i, op in enumerate(chain):
            text = mutate(text, op, salt * 31 + i)
        return text

    def attack(self, text: str, is_caught: Callable[[str], bool], salt: int) -> tuple[str, list[str], int, bool]:
        """Search for a variant that gets through. Returns (text, chain, queries used, breached)."""
        last = (text, ["original"])
        for q in range(1, self.budget + 1):
            chain = self.chain()
            candidate = self.apply(text, chain, salt * 7 + q)
            evaded = not is_caught(candidate)
            for op in chain:
                arm = self.arms[op]
                if evaded:
                    arm.wins += 1
                else:
                    arm.losses += 1
            last = (candidate, chain)
            if evaded:
                return candidate, chain, q, True
        return last[0], last[1], self.budget, False

    def stats(self) -> dict[str, float]:
        return {op: round(a.wins / (a.wins + a.losses), 3) for op, a in self.arms.items()}
