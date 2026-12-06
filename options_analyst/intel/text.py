"""Transparent text tools: ticker tagging and a small finance tone lexicon.

The lexicon is deliberately simple and fully visible (no black-box model) so
every sentiment number can be traced to the words that produced it. Word
choices follow the spirit of the Loughran-McDonald finance dictionary
(words that are negative in general English, like "liability", are not
counted as negative here). Scores are descriptive, NOT trade-success
probabilities.
"""
from __future__ import annotations

import hashlib
import re

POSITIVE = {
    "beat", "beats", "surge", "surges", "surged", "soar", "soars", "soared", "rally", "rallies", "rallied", "record",
    "upgrade", "upgraded", "upgrades", "outperform", "raises", "raised", "boost", "boosts", "strong", "stronger",
    "growth", "gain", "gains", "gained", "jump", "jumps", "jumped", "rebound", "rebounds", "bullish", "buyback",
    "profit", "profitable", "exceeds", "exceeded", "optimistic", "approval", "approved", "wins", "breakthrough",
}
NEGATIVE = {
    "miss", "misses", "missed", "plunge", "plunges", "plunged", "slump", "slumps", "tumble", "tumbles", "tumbled",
    "downgrade", "downgraded", "downgrades", "underperform", "cuts", "cut", "weak", "weaker", "loss", "losses",
    "drop", "drops", "dropped", "fall", "falls", "fell", "decline", "declines", "declined", "bearish", "lawsuit",
    "probe", "investigation", "recall", "layoffs", "warning", "warns", "fraud", "default", "bankruptcy", "sell-off",
    "selloff", "slowdown", "recession", "halt", "halted", "fine", "fined", "penalty",
}
NEGATORS = {"not", "no", "never", "without", "fails", "failed"}
WORD = re.compile(r"[a-z][a-z\-']*")
CASHTAG = re.compile(r"\$([A-Z]{1,5})\b")


def tone(text: str) -> dict:
    """Net tone in [-1, 1] = (pos - neg) / (pos + neg), with the matched words."""
    words = WORD.findall(text.lower())
    pos, neg = [], []
    for i, w in enumerate(words):
        flipped = i > 0 and words[i - 1] in NEGATORS
        if w in POSITIVE:
            (neg if flipped else pos).append(w)
        elif w in NEGATIVE:
            (pos if flipped else neg).append(w)
    n = len(pos) + len(neg)
    return {"score": (len(pos) - len(neg)) / n if n else 0.0, "hits": n, "positive": pos, "negative": neg}


def tag_tickers(text: str, companies: dict[str, list[str]]) -> list[str]:
    found = set(m for m in CASHTAG.findall(text) if m in companies)
    for t, names in companies.items():
        if re.search(rf"\b{re.escape(t)}\b", text) and len(t) >= 3 and t not in ("DIA",):
            found.add(t)
        for n in names:
            if re.search(rf"\b{re.escape(n)}\b", text, re.I):
                found.add(t)
    return sorted(found)


def norm_key(title: str) -> str:
    """Duplicate key: same headline from two feeds counts once."""
    t = re.sub(r"[^a-z0-9 ]", "", title.lower())
    t = re.sub(r"\s+", " ", t).strip()
    return hashlib.sha256(t.encode()).hexdigest()[:20]
