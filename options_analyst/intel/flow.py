"""Flow Scout: what the free option chains say about activity.

Measures, per underlying, from the 14-60 day expiries:
  * total option volume and open interest,
  * put/call ratio by volume and by open interest,
  * "unusual" contracts: volume >= MIN_VOLUME and volume > VOL_OI_MULT x open interest
    (more contracts traded today than were open yesterday suggests NEW positions),
  * today's total volume vs the median of earlier recorded days (needs the
    nightly recorder; until then the baseline is reported as unavailable).

What it CANNOT tell you: whether a trade was a buy or a sell, opening or
closing, a hedge or a bet. Free chains do not show trade direction. So
"unusual activity" is a fact about size, never a claim about intent.
"""
from __future__ import annotations

import statistics
from datetime import date
from pathlib import Path

from ..recorder import ROOT as REC_ROOT
from ..recorder import load_recorded, recorded_days
from .archive import IntelArchive

METHOD_VERSION = "flow-1.0"
MIN_VOLUME = 500
VOL_OI_MULT = 1.5
INTENT_NOTE = "Free chains do not show whether trades were buys or sells, opening or closing. Intent cannot be inferred."


def _g(o, k):
    return o.get(k) if isinstance(o, dict) else getattr(o, k, None)


def summarize_contracts(contracts: list) -> dict:
    vol = {"call": 0, "put": 0}
    oi = {"call": 0, "put": 0}
    unusual = []
    for o in contracts:
        kind, v, i = _g(o, "kind"), _g(o, "volume") or 0, _g(o, "open_interest") or 0
        if kind not in vol:
            continue
        vol[kind] += v
        oi[kind] += i
        if v >= MIN_VOLUME and v > VOL_OI_MULT * i:
            exp = _g(o, "expiry")
            unusual.append({"contract": _g(o, "occ_symbol"), "kind": kind, "strike": _g(o, "strike"),
                            "expiry": exp.isoformat() if isinstance(exp, date) else exp, "volume": v, "open_interest": i,
                            "vol_oi": round(v / i, 2) if i else None})
    unusual.sort(key=lambda u: -u["volume"])
    tv = vol["call"] + vol["put"]
    return {"total_volume": tv, "total_open_interest": oi["call"] + oi["put"],
            "call_volume": vol["call"], "put_volume": vol["put"],
            "pc_volume_ratio": round(vol["put"] / vol["call"], 3) if vol["call"] else None,
            "pc_oi_ratio": round(oi["put"] / oi["call"], 3) if oi["call"] else None,
            "unusual_count": len(unusual), "unusual": unusual[:10]}


def recorded_volume_baseline(sym: str, before: date, root: Path = REC_ROOT, lookback: int = 20) -> dict:
    vols = []
    for d in reversed(recorded_days(root)):
        try:
            day = date.fromisoformat(d)
        except ValueError:
            continue  # not a recording folder
        if day >= before:
            continue
        rec = load_recorded(sym, day, root)
        if rec:
            vols.append(sum((c.get("volume") or 0) for c in rec[1] if 14 <= (date.fromisoformat(c["expiry"]) - day).days <= 60))
        if len(vols) >= lookback:
            break
    if len(vols) < 5:
        return {"baseline_median": None, "baseline_days": len(vols),
                "note": f"Need 5 recorded days for a volume baseline, have {len(vols)} (run the nightly recorder)"}
    return {"baseline_median": statistics.median(vols), "baseline_days": len(vols)}


class FlowScout:
    def __init__(self, provider, archive: IntelArchive | None = None, rec_root: Path = REC_ROOT):
        self.provider = provider
        self.archive = archive
        self.rec_root = rec_root

    def read(self, sym: str, today: date | None = None) -> dict:
        today = today or date.today()
        try:
            exps = [e for e in self.provider.expirations(sym) if 14 <= (e - today).days <= 60]
            contracts = []
            for e in exps[:4]:
                contracts.extend(self.provider.chain(sym, e))
        except Exception as exc:  # noqa: BLE001
            return {"symbol": sym, "error": f"DATA UNAVAILABLE: {exc}", "intent_note": INTENT_NOTE}
        if not contracts:
            return {"symbol": sym, "error": "No 14-60 day contracts available", "intent_note": INTENT_NOTE}
        s = summarize_contracts(contracts)
        base = recorded_volume_baseline(sym, today, self.rec_root)
        if base["baseline_median"]:
            base["volume_vs_baseline"] = round(s["total_volume"] / base["baseline_median"], 2)
        label = _g(contracts[0], "provenance")
        out = {"symbol": sym, "as_of": today.isoformat(), "expiries": [e.isoformat() for e in exps[:4]], **s, **base,
               "data_label": getattr(label, "label", None), "method_version": METHOD_VERSION, "intent_note": INTENT_NOTE}
        if self.archive is not None:
            for f in ("pc_volume_ratio", "pc_oi_ratio", "total_volume", "unusual_count"):
                self.archive.add_feature(sym, f, out[f], "option_chain", METHOD_VERSION, None,
                                         {"data_label": out["data_label"]} if f == "pc_volume_ratio" else None)
            if out.get("volume_vs_baseline") is not None:
                self.archive.add_feature(sym, "volume_vs_baseline", out["volume_vs_baseline"], "option_chain", METHOD_VERSION)
        return out

