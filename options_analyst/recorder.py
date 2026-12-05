"""Nightly option-chain recorder (free route 2).

Each run saves, for every symbol, every expiry 14-120 days out, as an
immutable gzip JSON-lines file:

    var/chains/<YYYY-MM-DD>/<SYMBOL>.jsonl.gz

The first line is a header (underlying quote, source, label, recorded_at,
quality summary); every following line is one contract with bid/ask, IV,
Greeks, volume, open interest and the provider timestamp. Files are never
overwritten. After a few months this becomes free, real, point-in-time
history for backtests and for checking the modeled estimates.

Run after the US close (e.g. 4:30pm New York) via `python -m options_analyst.cli record`.
"""
from __future__ import annotations

import gzip
import json
from datetime import date, datetime, timezone
from pathlib import Path

from .audit import audit
from .data.models import OptionQuote
from .data.providers import MarketDataProvider
from .data.quality import check_option

ROOT = Path("var/chains")


def record_chains(provider: MarketDataProvider, symbols: list[str], today: date | None = None,
                  root: Path = ROOT, min_dte: int = 14, max_dte: int = 120) -> list[dict]:
    today = today or date.today()
    out_dir = root / today.isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = []
    for sym in symbols:
        row = {"symbol": sym, "file": None, "contracts": 0, "quarantined": 0, "errors": []}
        try:
            q = provider.quote(sym)
            exps = [e for e in provider.expirations(sym) if min_dte <= (e - today).days <= max_dte]
            contracts: list[OptionQuote] = []
            for e in exps:
                try:
                    contracts.extend(provider.chain(sym, e))
                except Exception as exc:  # noqa: BLE001
                    row["errors"].append(f"{e}: {exc}")
            reps = [check_option(o, today) for o in contracts]
            path = out_dir / f"{sym}.jsonl.gz"
            n = 1
            while path.exists():  # immutable: never overwrite an earlier recording
                n += 1
                path = out_dir / f"{sym}.{n}.jsonl.gz"
            header = {"type": "header", "symbol": sym, "recorded_at": datetime.now(timezone.utc).isoformat(),
                      "source": q.provenance.source, "label": q.provenance.label, "underlying": q.model_dump(mode="json"),
                      "expiries": [e.isoformat() for e in exps], "contracts": len(contracts),
                      "quarantined": sum(not r.ok for r in reps)}
            with gzip.open(path, "wt", encoding="utf-8") as fh:
                fh.write(json.dumps(header) + "\n")
                for o, r in zip(contracts, reps):
                    fh.write(json.dumps({"type": "option", **o.model_dump(mode="json"), "quality_ok": r.ok,
                                         "issues": [i.code for i in r.issues]}) + "\n")
            row.update(file=str(path), contracts=len(contracts), quarantined=header["quarantined"])
        except Exception as exc:  # noqa: BLE001
            row["errors"].append(str(exc))
        summary.append(row)
    audit("recorder.run", {"day": today.isoformat(), "symbols": len(symbols),
                           "contracts": sum(r["contracts"] for r in summary),
                           "errors": sum(len(r["errors"]) for r in summary)})
    return summary


def load_recorded(symbol: str, day: date, root: Path = ROOT) -> tuple[dict, list[dict]] | None:
    """Return (header, contracts) for the first recording of symbol on day, or None."""
    path = root / day.isoformat() / f"{symbol}.jsonl.gz"
    if not path.exists():
        return None
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        lines = [json.loads(l) for l in fh if l.strip()]
    return lines[0], lines[1:]


def recorded_days(root: Path = ROOT) -> list[str]:
    return sorted(p.name for p in root.glob("*") if p.is_dir()) if root.exists() else []
