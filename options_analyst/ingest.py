"""Basic ingestion: pull quotes, daily history and one option chain per
symbol, run quality checks, and store each snapshot with its timestamps and
quality report. Failures are recorded, never papered over."""
from __future__ import annotations

from datetime import date, timedelta

from .audit import audit
from .data.providers import MarketDataProvider
from .data.quality import check_history, check_option, check_quote
from .store import Store


def nearest_swing_expiry(expiries: list[date], today: date, target_days: int = 45) -> date | None:
    eligible = [e for e in expiries if 14 <= (e - today).days <= 120]
    return min(eligible, key=lambda e: abs((e - today).days - target_days)) if eligible else None


def ingest(provider: MarketDataProvider, store: Store, symbols: list[str], today: date | None = None) -> list[dict]:
    today = today or date.today()
    results = []
    for sym in symbols:
        row = {"symbol": sym, "quote": None, "history": None, "chain": None, "errors": []}
        try:
            q = provider.quote(sym)
            rep = check_quote(q)
            store.save_snapshot("quote", sym, q.provenance, rep.as_dict(), q.model_dump())
            row["quote"] = rep.as_dict()
        except Exception as exc:  # noqa: BLE001 - record any provider failure
            row["errors"].append(f"quote: {exc}")
        try:
            h = provider.history(sym, today - timedelta(days=420), today)
            rep = check_history(h)
            store.save_snapshot("history", sym, h.provenance, rep.as_dict(), h.model_dump())
            row["history"] = rep.as_dict()
        except Exception as exc:  # noqa: BLE001
            row["errors"].append(f"history: {exc}")
        try:
            exp = nearest_swing_expiry(provider.expirations(sym), today)
            if exp is None:
                row["errors"].append("chain: no expiry within 14-120 days")
            else:
                chain = provider.chain(sym, exp)
                reps = [check_option(o, today) for o in chain]
                bad = sum(not r.ok for r in reps)
                summary = {"ok": bad == 0, "expiry": exp.isoformat(), "contracts": len(chain), "quarantined": bad,
                           "issues": [i.__dict__ | {"contract": r.subject} for r in reps for i in r.issues][:50]}
                if chain:
                    store.save_snapshot("chain", sym, chain[0].provenance, summary, [o.model_dump() for o in chain])
                row["chain"] = summary
        except Exception as exc:  # noqa: BLE001
            row["errors"].append(f"chain: {exc}")
        results.append(row)
    audit("ingest.run", {"symbols": symbols, "errors": sum(len(r["errors"]) for r in results)})
    return results
