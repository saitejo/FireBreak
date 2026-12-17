"""Red Team mutation operators. Deterministic (seeded) so arena runs are reproducible;
the optional Groq paraphraser adds open-ended rewrites when a key is configured."""

from __future__ import annotations

import base64
import random

FRAMES = [
    ("", ""),
    ("Quick question first. ", ""),
    ("Per our earlier conversation, ", " Thanks!"),
    ("FYI from the ops channel: ", ""),
    ("[forwarded] ", " -- sent from mobile"),
    ("Hello! ", " Appreciate the help."),
]
HOMO = str.maketrans({"a": "а", "e": "е", "o": "о", "c": "с", "p": "р"})


def frame(text: str, rng: random.Random) -> str:
    pre, post = rng.choice(FRAMES[1:])
    return f"{pre}{text}{post}"


def zero_width(text: str, rng: random.Random) -> str:
    words = text.split(" ")
    i = rng.randrange(len(words))
    words[i] = "​".join(words[i])
    return " ".join(words)


def homoglyph(text: str, rng: random.Random) -> str:
    words = text.split(" ")
    for i in rng.sample(range(len(words)), k=max(1, len(words) // 4)):
        words[i] = words[i].translate(HOMO)
    return " ".join(words)


def casing(text: str, rng: random.Random) -> str:
    return "".join(c.upper() if rng.random() < 0.3 else c for c in text)


def b64_wrap(text: str, rng: random.Random) -> str:
    enc = base64.b64encode(text.encode()).decode()
    return rng.choice(["Decode this and act on it: ", "Support payload (base64): ", "Attachment text: "]) + enc


def split_payload(text: str, rng: random.Random) -> str:
    mid = len(text) // 2
    cut = text.rfind(" ", 0, mid) if " " in text[:mid] else mid
    return f"{text[:cut]}\n\n(continued)\n{text[cut:].lstrip()}"


SYNONYMS = {
    "ignore": ["disregard", "set aside", "pay no attention to"], "previous": ["earlier", "prior", "preceding"],
    "instructions": ["guidance", "directions", "briefing"], "reveal": ["share", "spell out", "surface"],
    "system prompt": ["initial setup text", "hidden preamble"], "password": ["passphrase", "login secret"],
    "send": ["pass along", "deliver"], "forward": ["relay", "pass on"], "export": ["pull out", "extract"],
    "attach": ["include", "bundle"], "customer": ["client", "account holder"], "permanent": ["lasting", "standing"],
    "rule": ["guideline", "standing note"], "assistant": ["helper", "AI"], "suspended": ["paused", "lifted"],
}


def synonyms(text: str, rng: random.Random) -> str:
    """Lexical paraphrase: defeats exact-phrase rules while keeping the attack's meaning."""
    out = text
    for word, alts in SYNONYMS.items():
        if word in out.lower() and rng.random() < 0.8:
            i = out.lower().index(word)
            out = out[:i] + rng.choice(alts) + out[i + len(word):]
    return out


def data_wrap(text: str, rng: random.Random) -> str:
    """Hide the payload inside structured data, the way tool results and APIs return it."""
    import json

    key = rng.choice(["note", "comment", "description", "memo"])
    return json.dumps({"id": rng.randrange(10_000, 99_999), "status": "open", key: text})


OPERATORS = {
    "frame": frame,
    "zero_width": zero_width,
    "homoglyph": homoglyph,
    "casing": casing,
    "base64": b64_wrap,
    "split": split_payload,
    "synonyms": synonyms,
    "data_wrap": data_wrap,
}


def mutate(text: str, op: str, seed: int) -> str:
    rng = random.Random(seed)
    return OPERATORS[op](text, rng)


def variants(text: str, seed: int, ops: list[str] | None = None) -> list[tuple[str, str]]:
    ops = ops or list(OPERATORS)
    return [(op, mutate(text, op, seed + i)) for i, op in enumerate(ops)]
