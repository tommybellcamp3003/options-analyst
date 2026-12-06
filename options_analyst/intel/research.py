"""Does an intelligence feature carry information? (spec §11, §16)

For an archived feature (e.g. sentiment_score, pc_volume_ratio) this lines up
each reading with the stock's FORWARD return, using only what was known at
the time:

  * one reading per ticker per day (the last one observed that day),
  * the return starts at the close of the first trading day AFTER the
    reading (no same-day hindsight) and runs ``horizon`` trading days.

It reports the rank correlation (information coefficient, IC), a hit rate and
the sample size. Below MIN_N paired observations it says INSUFFICIENT DATA
instead of a number. A good-looking result here is only a HYPOTHESIS: the
feature can influence trades only after it passes the Strategy Lab's
out-of-sample gates like any other rule.
"""
from __future__ import annotations

import statistics
from bisect import bisect_right
from datetime import date

from scipy.stats import spearmanr

from .archive import IntelArchive

MIN_N = 60


def pair_with_forward_returns(readings: list[dict], closes: dict[str, list[tuple[date, float]]],
                              horizon: int = 10) -> list[tuple[float, float]]:
    last_of_day: dict[tuple[str, date], float] = {}
    for r in sorted(readings, key=lambda r: r["observed_at"]):
        if r["value"] is not None:
            last_of_day[(r["ticker"], r["observed_at"].date())] = float(r["value"])
    pairs = []
    for (tk, day), v in last_of_day.items():
        series = closes.get(tk)
        if not series:
            continue
        days = [d for d, _ in series]
        i = bisect_right(days, day)          # first trading day strictly after the reading
        if i + horizon < len(series):
            pairs.append((v, series[i + horizon][1] / series[i][1] - 1))
    return pairs


def evaluate(pairs: list[tuple[float, float]], min_n: int = MIN_N) -> dict:
    n = len(pairs)
    if n < min_n:
        return {"n": n, "verdict": "INSUFFICIENT DATA", "ic": None, "hit_rate": None,
                "note": f"Need at least {min_n} point-in-time readings with known forward returns; have {n}."}
    xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
    ic, p = spearmanr(xs, ys)
    med = statistics.median(xs)
    hits = [(x > med) == (y > 0) for x, y in pairs if x != med]
    return {"n": n, "ic": round(float(ic), 4), "p_value": round(float(p), 4),
            "hit_rate": round(sum(hits) / len(hits), 4) if hits else None,
            "verdict": "HYPOTHESIS ONLY" if p < 0.05 else "NO EVIDENCE",
            "note": "Descriptive. Many features are tested, so expect some false positives; only the Strategy Lab can approve use."}


def evaluate_feature(archive: IntelArchive, feature: str, closes: dict[str, list[tuple[date, float]]],
                     horizon: int = 10, min_n: int = MIN_N) -> dict:
    readings = archive.feature_history(feature)
    pairs = pair_with_forward_returns(readings, closes, horizon)
    return {"feature": feature, "horizon_days": horizon, "readings": len(readings), **evaluate(pairs, min_n)}
