"""Sentiment Gauge (0-100) from free sources.

Inputs:
  * StockTwits public symbol stream: the share of self-tagged Bullish vs
    Bearish messages (the 30 most recent messages). Untagged messages are
    counted for chatter only, never guessed.
  * News tone: the transparent lexicon score of headlines archived for the
    ticker in the last 3 days (see intel.text).

The score is DESCRIPTIVE. It is not a probability that a trade will work,
and it has no influence on any strategy until the Strategy Lab shows, out of
sample, that it adds value (see intel.research).

Bands: 0-20 extremely bearish, 21-40 bearish, 41-59 neutral,
60-79 bullish, 80-100 extremely bullish. Missing stays missing.
"""
from __future__ import annotations

import statistics
from datetime import timedelta

from ..safety import SafeClient
from .archive import IntelArchive, now
from .news import _when

METHOD_VERSION = "sent-1.0"
FULL_WEIGHT_N = 30          # samples at which a component gets full weight
MIN_SCORE_N = 3             # fewer scored samples than this -> no score
MIN_BASELINE = 5            # archived chatter readings needed before calling a spike
SPIKE_MULT = 2.0


def band(score: float | None) -> str:
    if score is None:
        return "INSUFFICIENT DATA"
    if score <= 20:
        return "extremely bearish"
    if score <= 40:
        return "bearish"
    if score < 60:
        return "neutral"
    if score < 80:
        return "bullish"
    return "extremely bullish"


def parse_stocktwits(payload: dict) -> dict:
    """-> {messages, bullish, bearish, untagged, msgs_per_hour}."""
    msgs = payload.get("messages") or []
    bull = bear = 0
    times = []
    for m in msgs:
        s = ((m.get("entities") or {}).get("sentiment") or {}) or {}
        if s.get("basic") == "Bullish":
            bull += 1
        elif s.get("basic") == "Bearish":
            bear += 1
        t = _when(m.get("created_at"))
        if t:
            times.append(t)
    rate = None
    if len(times) >= 2:
        hours = (max(times) - min(times)).total_seconds() / 3600
        rate = round(len(times) / hours, 3) if hours > 0 else None
    return {"messages": len(msgs), "bullish": bull, "bearish": bear, "untagged": len(msgs) - bull - bear,
            "msgs_per_hour": rate}


def combine(social: dict | None, news_tone: float | None, news_n: int) -> dict:
    """Weighted blend. Each component's weight grows with its sample size up to FULL_WEIGHT_N."""
    parts = []
    if social and (social["bullish"] + social["bearish"]) > 0:
        n = social["bullish"] + social["bearish"]
        parts.append(("social", social["bullish"] / n, min(n, FULL_WEIGHT_N) / FULL_WEIGHT_N, n))
    if news_tone is not None and news_n > 0:
        parts.append(("news", (news_tone + 1) / 2, min(news_n, FULL_WEIGHT_N) / FULL_WEIGHT_N, news_n))
    if sum(p[3] for p in parts) < MIN_SCORE_N:
        parts = []
    if not parts:
        return {"score": None, "band": band(None), "confidence": "none", "components": {}}
    w = sum(p[2] for p in parts)
    score = round(100 * sum(p[1] * p[2] for p in parts) / w, 1)
    n_total = sum(p[3] for p in parts)
    conf = "low" if n_total < 10 else "medium" if n_total < 30 else "high"
    return {"score": score, "band": band(score), "confidence": conf,
            "components": {p[0]: {"value_0_100": round(100 * p[1], 1), "n": p[3], "weight": round(p[2] / w, 3)} for p in parts}}


class SentimentGauge:
    def __init__(self, archive: IntelArchive, client: SafeClient | None = None, use_stocktwits: bool = True):
        self.archive = archive
        self.client = client or SafeClient()
        self.use_stocktwits = use_stocktwits

    def _social(self, sym: str) -> tuple[dict | None, str | None]:
        if not self.use_stocktwits:
            return None, "StockTwits disabled"
        try:
            r = self.client.get(f"https://api.stocktwits.com/api/2/streams/symbol/{sym}.json")
            return parse_stocktwits(r.json()), None
        except Exception as exc:  # noqa: BLE001
            return None, f"StockTwits UNAVAILABLE: {exc}"

    def _chatter_spike(self, sym: str, rate: float | None) -> dict:
        hist = [h["value"] for h in self.archive.feature_history("chatter_msgs_per_hour", sym) if h["value"] is not None]
        if rate is None or len(hist) < MIN_BASELINE:
            return {"spike": None, "baseline_median": statistics.median(hist) if hist else None, "baseline_n": len(hist),
                    "note": f"Need {MIN_BASELINE} archived readings for a baseline, have {len(hist)}"}
        med = statistics.median(hist)
        return {"spike": bool(med > 0 and rate >= SPIKE_MULT * med), "baseline_median": med, "baseline_n": len(hist),
                "ratio": round(rate / med, 2) if med else None}

    def read(self, sym: str, archive_it: bool = True) -> dict:
        social, err = self._social(sym)
        news = [n for n in self.archive.recent_news(now() - timedelta(days=3), sym) if n["tone"] is not None]
        news_tone = statistics.fmean(n["tone"] for n in news) if news else None
        out = {"symbol": sym, "observed_at": now().isoformat(), "method_version": METHOD_VERSION,
               **combine(social, news_tone, len(news)), "social": social, "social_error": err,
               "news_tone": round(news_tone, 3) if news_tone is not None else None, "news_n": len(news),
               "chatter": self._chatter_spike(sym, social["msgs_per_hour"] if social else None),
               "caveat": "Descriptive only. Not a forecast and not used by any strategy until validated out of sample."}
        if archive_it:
            src = "stocktwits+news_lexicon"
            self.archive.add_feature(sym, "sentiment_score", out["score"], src, METHOD_VERSION, out["confidence"],
                                     {"components": out["components"]})
            if social:
                tagged = social["bullish"] + social["bearish"]
                self.archive.add_feature(sym, "social_bull_share", social["bullish"] / tagged if tagged else None,
                                         "stocktwits", METHOD_VERSION, None, social)
                self.archive.add_feature(sym, "chatter_msgs_per_hour", social["msgs_per_hour"], "stocktwits", METHOD_VERSION)
            self.archive.add_feature(sym, "news_tone", news_tone, "news_lexicon", METHOD_VERSION, None, {"n": len(news)})
        return out
