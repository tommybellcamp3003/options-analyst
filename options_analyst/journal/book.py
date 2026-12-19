"""Journal storage and actions: pods, trades, summaries and Excel export."""
from __future__ import annotations

import os
import re
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy import delete, insert, select, update

from ..audit import audit
from ..store import Store, journal_pods, journal_trades
from . import stats

POD_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _\-]{0,39}$")
EDITABLE = {"pod", "ticker", "kind", "side", "strike", "expiry", "entry_at", "entry_price", "contracts", "exit_at",
            "exit_price", "fees", "delta_entry", "iv_entry", "planned_stop", "planned_target", "followed_plan",
            "setup_type", "app_grade", "rules_broken", "rule_cost", "notes"}
DEFAULT_POD = "Main"


class JournalError(ValueError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _dt(v) -> datetime | None:
    """Accepts a datetime, a date, or an ISO string ('2026-12-18' or '2026-12-18T10:31')."""
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.replace(tzinfo=None)
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day)
    try:
        return datetime.fromisoformat(str(v).strip().replace("Z", "")).replace(tzinfo=None)
    except ValueError as exc:
        raise JournalError(f"Not a date/time: {v!r}") from exc


def _d(v) -> date:
    if isinstance(v, date) and not isinstance(v, datetime):
        return v
    d = _dt(v)
    if d is None:
        raise JournalError("Expiration date is required")
    return d.date()


def safe_filename(pod: str) -> str:
    return re.sub(r"[^A-Za-z0-9_\-]+", "_", pod.strip()).strip("_") or "pod"


class Journal:
    def __init__(self, store: Store, out_dir: str | Path | None = None, default_balance: float | None = None,
                 provider=None):
        self.store = store
        self.out_dir = Path(out_dir or os.environ.get("OA_JOURNAL_DIR", "var/journal"))
        self.default_balance = float(default_balance if default_balance is not None
                                     else os.environ.get("OA_JOURNAL_START_BALANCE", "10000"))
        self.provider = provider

    # -------------------------------------------------------------- pods
    def pods(self) -> list[dict]:
        with self.store.engine.connect() as c:
            return [dict(r) for r in c.execute(select(journal_pods).order_by(journal_pods.c.id)).mappings().all()]

    def pod(self, name: str) -> dict | None:
        return next((p for p in self.pods() if p["name"].lower() == name.strip().lower()), None)

    def set_pod(self, name: str, starting_balance: float | None = None, note: str | None = None) -> dict:
        name = (name or "").strip()
        if not POD_NAME.match(name):
            raise JournalError("Pod name: 1-40 letters, numbers, spaces, - or _")
        if starting_balance is not None and starting_balance <= 0:
            raise JournalError("Starting balance must be more than 0")
        existing = self.pod(name)
        if existing is None:
            clash = next((p["name"] for p in self.pods() if safe_filename(p["name"]).lower() == safe_filename(name).lower()), None)
            if clash:
                raise JournalError(f"Too close to the existing pod '{clash}' (they would share one Excel file)")
        with self.store.engine.begin() as c:
            if existing:
                vals = {k: v for k, v in (("starting_balance", starting_balance), ("note", note)) if v is not None}
                if vals:
                    c.execute(update(journal_pods).where(journal_pods.c.id == existing["id"]).values(**vals))
            else:
                c.execute(insert(journal_pods).values(
                    name=name, starting_balance=starting_balance or self.default_balance, note=note, created_at=_now()))
        audit("journal_pod_saved", {"pod": name, "starting_balance": starting_balance, "new": existing is None})
        p = self.pod(name)
        assert p is not None
        return p

    def _pod_name(self, name: str | None) -> str:
        name = (name or DEFAULT_POD).strip()
        p = self.pod(name)
        return p["name"] if p else self.set_pod(name)["name"]

    # ------------------------------------------------------------ trades
    def _clean(self, data: dict, partial: bool = False) -> dict:
        exact_iv = None
        if data.get("iv_entry_pct") not in (None, ""):
            try:
                exact_iv = float(data.pop("iv_entry_pct")) / 100  # always a percent: 32 -> 0.32, 300 -> 3.0
            except (TypeError, ValueError) as exc:
                raise JournalError("IV at entry must be a number") from exc
            data["iv_entry"] = exact_iv
        data.pop("iv_entry_pct", None)
        unknown = set(data) - EDITABLE
        if unknown:
            raise JournalError(f"Unknown field(s): {', '.join(sorted(unknown))}")
        v: dict = {}
        for k, x in data.items():
            if isinstance(x, str):
                x = x.strip()
                if x == "" and k not in ("notes",):
                    x = None
            v[k] = x
        if "ticker" in v and v["ticker"]:
            v["ticker"] = v["ticker"].upper()
            if not re.fullmatch(r"[A-Z0-9.\-^]{1,12}", v["ticker"]):
                raise JournalError("Ticker looks wrong")
        if "kind" in v and v["kind"]:
            v["kind"] = {"c": "call", "p": "put"}.get(v["kind"].lower(), v["kind"].lower())
            if v["kind"] not in ("call", "put"):
                raise JournalError("Call or put?")
        if "side" in v:
            if v["side"] is None and partial:
                raise JournalError("side cannot be blank")
            v["side"] = (v["side"] or "long").lower()
            v["side"] = {"buy": "long", "bought": "long", "sell": "short", "sold": "short"}.get(v["side"], v["side"])
            if v["side"] not in ("long", "short"):
                raise JournalError("Side must be long (bought) or short (sold)")
        for k in ("entry_at", "exit_at"):
            if k in v:
                v[k] = _dt(v[k])
        if "expiry" in v and v["expiry"] is not None:
            v["expiry"] = _d(v["expiry"])
        for k in ("strike", "entry_price", "exit_price", "fees", "delta_entry", "iv_entry", "planned_stop",
                  "planned_target", "rule_cost"):
            if k in v and v[k] is not None:
                try:
                    v[k] = float(v[k])
                except (TypeError, ValueError) as exc:
                    raise JournalError(f"{k.replace('_', ' ')} must be a number") from exc
                if k in ("strike", "entry_price", "exit_price", "fees", "planned_stop", "planned_target") and v[k] < 0:
                    raise JournalError(f"{k.replace('_', ' ')} cannot be negative")
        if v.get("strike") is not None and v["strike"] <= 0:
            raise JournalError("Strike must be more than 0")
        if exact_iv is None and v.get("iv_entry") is not None and v["iv_entry"] >= 3:
            v["iv_entry"] = v["iv_entry"] / 100  # typed as a percent, e.g. 32 -> 0.32 (300%+ IV as a decimal is not realistic)
        if v.get("delta_entry") is not None and abs(v["delta_entry"]) > 1:
            if abs(v["delta_entry"]) > 100:
                raise JournalError("Delta should be between -1 and 1 (or -100 and 100)")
            v["delta_entry"] = v["delta_entry"] / 100
        if "contracts" in v and v["contracts"] is not None:
            try:
                v["contracts"] = int(v["contracts"])
            except (TypeError, ValueError) as exc:
                raise JournalError("Contracts must be a whole number") from exc
            if v["contracts"] <= 0:
                raise JournalError("Contracts must be 1 or more")
        if "followed_plan" in v and isinstance(v["followed_plan"], str):
            v["followed_plan"] = {"y": True, "yes": True, "true": True, "n": False, "no": False, "false": False}.get(
                v["followed_plan"].lower())
        if "app_grade" in v and v["app_grade"]:
            v["app_grade"] = v["app_grade"].upper()[:8]
        if "rules_broken" in v:
            r = v["rules_broken"]
            if isinstance(r, str):
                r = [x for x in re.split(r"[;,\n]", r)]
            v["rules_broken"] = [x.strip()[:80] for x in (r or []) if x and x.strip()]
        if not partial:
            for k in ("ticker", "kind", "strike", "expiry", "entry_at", "entry_price", "contracts"):
                if v.get(k) is None:
                    raise JournalError(f"{k.replace('_', ' ')} is required")
        return v

    @staticmethod
    def _check(t: dict) -> None:
        if (t.get("exit_price") is None) != (t.get("exit_at") is None):
            raise JournalError("To close a trade give both the exit price and the exit date")
        if t.get("exit_at") and t["exit_at"] < t["entry_at"]:
            raise JournalError("Exit date is before the entry date")

    def _fill_greeks(self, v: dict) -> None:
        """Delta and IV are read from the live chain only when the trade was
        entered today, because today's Greeks are not 'at entry' for an older trade."""
        if v.get("delta_entry") is not None and v.get("iv_entry") is not None:
            v.setdefault("greeks_source", "entered")
            return
        if v.get("delta_entry") is not None or v.get("iv_entry") is not None:
            v["greeks_source"] = "entered"
        if self.provider is None or v["entry_at"].date() != date.today():
            return
        try:
            q = next((o for o in self.provider.chain(v["ticker"], v["expiry"])
                      if o.kind == v["kind"] and abs(o.strike - v["strike"]) < 1e-6), None)
        except Exception:  # noqa: BLE001 - data outages must never block logging a trade
            return
        if q is None:
            return
        filled = False
        if v.get("delta_entry") is None and q.delta is not None:
            v["delta_entry"], filled = round(q.delta, 4), True
        if v.get("iv_entry") is None and q.iv is not None:
            v["iv_entry"], filled = round(q.iv, 4), True
        if filled:
            v["greeks_source"] = f"chain: {q.provenance.source} ({q.provenance.label})"

    def add_trade(self, data: dict, export: bool = True) -> dict:
        v = self._clean(dict(data))
        v["pod"] = self._pod_name(v.get("pod"))
        v.setdefault("side", "long")
        v["side"] = v["side"] or "long"
        v["fees"] = v.get("fees") or 0.0
        self._check(v)
        self._fill_greeks(v)
        now = _now()
        with self.store.engine.begin() as c:
            tid = c.execute(insert(journal_trades).values(**v, created_at=now, updated_at=now)).inserted_primary_key[0]
        audit("journal_trade_added", {"id": tid, "pod": v["pod"], "ticker": v["ticker"]})
        if export:
            self.export()
        return self.trade(tid)

    def trade(self, tid: int) -> dict:
        with self.store.engine.connect() as c:
            r = c.execute(select(journal_trades).where(journal_trades.c.id == tid)).mappings().first()
        if r is None:
            raise KeyError(tid)
        return stats.enrich(dict(r))

    def update_trade(self, tid: int, changes: dict, export: bool = True) -> dict:
        cur = self.trade(tid)
        v = self._clean(dict(changes), partial=True)
        if "pod" in v:
            v["pod"] = self._pod_name(v["pod"])
        if v.get("fees", 0) is None:
            v["fees"] = 0.0
        for k in ("ticker", "kind", "strike", "expiry", "entry_at", "entry_price", "contracts", "side"):
            if k in v and v[k] is None:
                raise JournalError(f"{k.replace('_', ' ')} cannot be blank")
        if "delta_entry" in v or "iv_entry" in v:
            v["greeks_source"] = "entered"
        self._check({k: cur.get(k) for k in EDITABLE} | v)
        with self.store.engine.begin() as c:
            c.execute(update(journal_trades).where(journal_trades.c.id == tid).values(**v, updated_at=_now()))
        audit("journal_trade_updated", {"id": tid, "fields": sorted(v)})
        if export:
            self.export()
        return self.trade(tid)

    def close_trade(self, tid: int, exit_price: float, exit_at=None, **extra) -> dict:
        return self.update_trade(tid, {"exit_price": exit_price, "exit_at": exit_at or datetime.now()} | extra)

    def delete_trade(self, tid: int) -> None:
        t = self.trade(tid)
        with self.store.engine.begin() as c:
            c.execute(delete(journal_trades).where(journal_trades.c.id == tid))
        audit("journal_trade_deleted", {"id": tid, "pod": t["pod"], "ticker": t["ticker"],
                                        "entry_at": t["entry_at"], "pnl": t["pnl"]})
        self.export()

    def raw_trades(self, pod: str | None = None) -> list[dict]:
        q = select(journal_trades).order_by(journal_trades.c.entry_at, journal_trades.c.id)
        if pod:
            q = q.where(journal_trades.c.pod == pod)
        with self.store.engine.connect() as c:
            return [dict(r) for r in c.execute(q).mappings().all()]

    def trades(self, pod: str | None = None) -> list[dict]:
        return [stats.enrich(t) for t in self.raw_trades(pod)]

    # ---------------------------------------------------------- summaries
    def starting_balance(self, pod: str | None = None) -> float:
        if pod:
            p = self.pod(pod)
            if p is None:
                raise KeyError(pod)
            return p["starting_balance"]
        return sum(p["starting_balance"] for p in self.pods())

    def summary(self, pod: str | None = None) -> dict:
        if pod:
            p = self.pod(pod)
            if p is None:
                raise KeyError(pod)
            pod = p["name"]
        trades = self.raw_trades(pod)
        out = {"pod": pod or "ALL PODS", "starting_balance": self.starting_balance(pod)}
        out |= stats.summary(out["starting_balance"], trades)
        out["current_balance"] = out["all_time"]["ending_balance"]
        if not pod:
            out["pods"] = [self._pod_row(p) for p in self.pods()]
        return out

    def _pod_row(self, p: dict) -> dict:
        s = stats.period_stats(p["starting_balance"], stats.closed_sorted(self.raw_trades(p["name"])))
        return {"pod": p["name"], "note": p.get("note"), "starting_balance": p["starting_balance"],
                "balance": s["ending_balance"], "total_pnl": s["total_pnl"], "trades": s["trades"],
                "win_rate": s["win_rate"], "open_trades": sum(not stats.is_closed(t) for t in self.raw_trades(p["name"])),
                "drawdown": s["drawdown"], "rules_cost": s["rules_cost"]}

    # ------------------------------------------------------------- Excel
    def pod_path(self, pod: str) -> Path:
        return self.out_dir / "pods" / f"{safe_filename(pod)}.xlsx"

    def master_path(self) -> Path:
        return self.out_dir / "Master.xlsx"

    def export(self) -> dict:
        """Rebuild every workbook from the database."""
        from .excel import write_master, write_pod

        (self.out_dir / "pods").mkdir(parents=True, exist_ok=True)
        paths: dict = {}
        errors: dict = {}
        jobs = [(p["name"], lambda n=p["name"]: write_pod(self, n, self.pod_path(n))) for p in self.pods()]
        jobs.append(("MASTER", lambda: write_master(self, self.master_path())))
        for name, job in jobs:
            try:
                paths[name] = str(job())
            except OSError as exc:  # e.g. the workbook is open in Excel on Windows
                errors[name] = f"Could not write ({exc.__class__.__name__}). Close the file in Excel and press Rebuild."
        if errors:
            audit("journal_export_failed", {"errors": errors})
        return {"files": paths, "errors": errors}
