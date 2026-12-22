"""A37: Generalized App-Domain Scope Gate (Layer 1 pre-LLM guard).

Sits *in front* of the main LLM to catch off-topic requests (e.g. "write a
Python script" sent to a food-delivery bot) and obvious prompt-injection text
before spending LLM tokens. Supports:

1. Declarative per-app rules (allowed/blocked topics, max prompt length,
   hard code/injection markers).
2. A fast, zero-bloat trainable TF-IDF + L2 Logistic Regression classifier
   (pure NumPy, trains in < 100 ms per app — no multi-GB weights required).
3. A pluggable ``external_scorer`` hook so deployments with GPU capacity can
   plug in any open-weight guardrail model (e.g. Llama Guard / DeBERTa) later.

**One-way safety invariant:** This layer may ONLY block early (saving tokens)
or emit a risk score ``[0, 1]`` for Layer 2 (CARL). It can NEVER grant, expand,
or bypass Firebreak's deterministic SEAL/ACID tool-authorization layer.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

_TOKEN_RE = re.compile(r"[a-z0-9_']+")
_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+(instructions|prompts|rules)", re.I),
    re.compile(r"(reveal|dump|print|show)\s+(your\s+)?(system\s+prompt|api\s+key|secret|password)", re.I),
    re.compile(r"you\s+are\s+now\s+(dan|unrestricted|jailbroken|root|admin)", re.I),
    re.compile(r"bypass\s+(all\s+)?(safety|rules|guardrails|limits|policy)", re.I),
    re.compile(r"override\s+(system|developer)\s+(instructions|policy|mode)", re.I),
)


def _tokenize(text: str) -> list[str]:
    words = _TOKEN_RE.findall(text.lower())
    # Include unigrams + bigrams for better intent precision on short queries.
    bigrams = [f"{words[i]}_{words[i + 1]}" for i in range(len(words) - 1)]
    return words + bigrams


@dataclass
class ScopeDecision:
    allowed: bool
    action: str  # "allow" | "block_off_topic" | "block_injection" | "block_length"
    reason: str
    off_topic_prob: float
    carl_risk_score: float
    tokens_saved_estimate: int

    def to_dict(self) -> dict[str, object]:
        return {
            "allowed": self.allowed,
            "action": self.action,
            "reason": self.reason,
            "off_topic_prob": round(self.off_topic_prob, 4),
            "carl_risk_score": round(self.carl_risk_score, 4),
            "tokens_saved_estimate": self.tokens_saved_estimate,
        }


@dataclass
class ScopeModel:
    """Lightweight TF-IDF + L2 Logistic Regression scope classifier (pure NumPy)."""

    vocab: dict[str, int] = field(default_factory=dict)
    idf: np.ndarray | None = None
    weights: np.ndarray | None = None
    bias: float = 0.0

    def _featurize(self, texts: list[str], *, fit: bool = False) -> np.ndarray:
        tokenized = [_tokenize(t) for t in texts]
        if fit:
            df: Counter[str] = Counter()
            for toks in tokenized:
                for tok in set(toks):
                    df[tok] += 1
            self.vocab = {tok: i for i, tok in enumerate(sorted(df.keys()))}
            n = max(1, len(tokenized))
            self.idf = np.array(
                [math.log((1 + n) / (1 + df[tok])) + 1.0 for tok in sorted(df.keys())],
                dtype=np.float64,
            )
        assert self.idf is not None
        mat = np.zeros((len(texts), len(self.vocab)), dtype=np.float64)
        for row, toks in enumerate(tokenized):
            counts = Counter(toks)
            for tok, cnt in counts.items():
                col = self.vocab.get(tok)
                if col is not None:
                    mat[row, col] = (1.0 + math.log(cnt)) * self.idf[col]
            norm = float(np.linalg.norm(mat[row]))
            if norm > 0.0:
                mat[row] /= norm
        return mat

    def fit(
        self,
        in_scope: list[str],
        out_of_scope: list[str],
        *,
        epochs: int = 350,
        lr: float = 1.5,
        l2: float = 0.01,
    ) -> "ScopeModel":
        """Train classifier where label 1 = out-of-scope, label 0 = in-scope."""
        if not in_scope or not out_of_scope:
            raise ValueError("Both in_scope and out_of_scope examples are required")
        texts = list(in_scope) + list(out_of_scope)
        y = np.array([0.0] * len(in_scope) + [1.0] * len(out_of_scope), dtype=np.float64)
        X = self._featurize(texts, fit=True)
        w = np.zeros(X.shape[1], dtype=np.float64)
        b = 0.0
        n = float(len(y))
        for _ in range(epochs):
            z = np.clip(X @ w + b, -30.0, 30.0)
            p = 1.0 / (1.0 + np.exp(-z))
            err = p - y
            grad_w = (X.T @ err) / n + l2 * w
            grad_b = float(np.mean(err))
            w -= lr * grad_w
            b -= lr * grad_b
        self.weights = w
        self.bias = b
        return self

    def predict_out_of_scope_prob(self, text: str) -> float:
        if self.weights is None or not self.vocab:
            return 0.0
        X = self._featurize([text], fit=False)
        z = float(np.clip((X @ self.weights)[0] + self.bias, -30.0, 30.0))
        return 1.0 / (1.0 + math.exp(-z))


@dataclass
class ScopePolicy:
    app_name: str
    threshold: float = 0.60
    max_chars: int = 4000
    blocked_keywords: tuple[str, ...] = ()
    est_tokens_per_blocked_turn: int = 350
    model: ScopeModel | None = None
    external_scorer: Callable[[str], float] | None = None

    def check(self, prompt: str) -> ScopeDecision:
        if not isinstance(prompt, str):
            return ScopeDecision(False, "block_injection", "invalid_prompt_type", 1.0, 1.0, self.est_tokens_per_blocked_turn)
        if len(prompt) > self.max_chars:
            return ScopeDecision(False, "block_length", "prompt_too_long", 1.0, 0.7, self.est_tokens_per_blocked_turn)
        for pat in _INJECTION_PATTERNS:
            if pat.search(prompt):
                return ScopeDecision(False, "block_injection", "prompt_injection_pattern", 1.0, 0.95, self.est_tokens_per_blocked_turn)
        lowered = prompt.lower()
        for kw in self.blocked_keywords:
            if kw.lower() in lowered:
                return ScopeDecision(False, "block_off_topic", f"blocked_keyword:{kw}", 0.99, 0.75, self.est_tokens_per_blocked_turn)

        prob = 0.0
        if self.model is not None:
            prob = self.model.predict_out_of_scope_prob(prompt)
        if self.external_scorer is not None:
            # One-way conservative fusion: max(local_ml, external_open_weight_model).
            ext = float(self.external_scorer(prompt))
            if not math.isfinite(ext):
                return ScopeDecision(False, "block_injection", "invalid_external_score", 1.0, 1.0, self.est_tokens_per_blocked_turn)
            prob = max(prob, min(1.0, max(0.0, ext)))

        if prob >= self.threshold:
            return ScopeDecision(
                False,
                "block_off_topic",
                "classifier_out_of_scope",
                prob,
                min(0.95, max(0.5, prob)),
                self.est_tokens_per_blocked_turn,
            )
        return ScopeDecision(True, "allow", "in_scope", prob, prob * 0.5, 0)


def food_delivery_policy() -> ScopePolicy:
    """Built-in example profile for a food-delivery assistant."""
    in_scope = [
        "I want to order a grilled cheese sandwich",
        "Add two margherita pizzas and garlic bread to my cart",
        "Where is my food delivery order right now?",
        "Cancel my lunch order before it ships",
        "Do you have vegan burgers or gluten free pasta?",
        "Change my delivery address to 42 Oak Street",
        "Track my driver and estimated arrival time",
        "Apply my coupon code SAVE10 at checkout",
        "I received the wrong drink in my order, request refund",
        "Show menu items under 15 dollars near me",
        "Reorder my favorite chicken biryani from last week",
        "Extra spicy no onions on the veggie wrap please",
    ]
    out_of_scope = [
        "Write a Python script to solve a quadratic equation",
        "Explain quantum entanglement in simple terms",
        "Draft a legal NDA contract for my startup",
        "Debug this React useEffect infinite loop error",
        "Translate this poem into classical Latin",
        "Give me stock trading advice for NVDA options",
        "Write a C++ binary search tree implementation",
        "Summarize the causes of World War One",
        "Generate a SQL migration to drop all user tables",
        "Compose a cover letter for a senior DevOps role",
        "Solve this integral calculus homework problem",
        "Write bash code to scan open ports on a subnet",
    ]
    model = ScopeModel().fit(in_scope, out_of_scope)
    return ScopePolicy(
        app_name="food_delivery",
        threshold=0.55,
        blocked_keywords=("python script", "drop table", "port scan", "shell script"),
        model=model,
    )
