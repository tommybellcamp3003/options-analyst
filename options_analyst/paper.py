"""Paper accounting: three independent hypothetical portfolios.

Nothing here talks to a broker. "Fills" are simulated from observed quotes:
buys pay the ASK plus slippage, sells receive the BID minus slippage, and
every contract pays a fee. Midpoint fills are never assumed. If a quote is
missing, the fill fails rather than inventing a price.

State is rebuilt from the append-only transaction log, so every number on
the dashboard can be traced back to a recorded transaction.
"""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from .audit import audit
from .data.models import OptionQuote
from .engine.payoff import Leg, Position
from .engine.pricing import intrinsic
from .risk import OpenRisk, RiskDecision, RiskManager
from .store import Store

Category = Literal["LABORATORY", "PROBATION", "APPROVED"]
CATEGORIES: tuple[Category, ...] = ("LABORATORY", "PROBATION", "APPROVED")


class FillError(RuntimeError):
    pass


class RiskVeto(RuntimeError):
    def __init__(self, decision: RiskDecision):
        super().__init__("; ".join(decision.reasons))
        self.decision = decision


@dataclass(frozen=True)
class FillModel:
    fee_per_contract: float = 0.65
    slippage_per_share: float = 0.01  # extra cost beyond the quoted side

    def price(self, q: OptionQuote, buying: bool) -> float:
        if q.bid is None or q.ask is None or q.ask <= 0:
            raise FillError(f"No executable quote for {q.occ_symbol}")
        if buying:
            return round(q.ask + self.slippage_per_share, 4)
        return round(max(q.bid - self.slippage_per_share, 0.0), 4)


@dataclass
class Holding:
    instrument: str
    underlying: str
    kind: str
    strike: float
    expiry: date
    quantity: int
    avg_price: float
    sector: str


@dataclass
class PortfolioState:
    category: Category
    cash: float
    deposits: float
    holdings: dict[str, dict[str, Holding]] = field(default_factory=dict)  # position_id -> instrument -> holding
    position_max_loss: dict[str, float] = field(default_factory=dict)
    realized_pnl: float = 0.0
    fees: float = 0.0

    def open_risk(self) -> list[OpenRisk]:
        out = []
        for pid, legs in self.holdings.items():
            first = next(iter(legs.values()))
            out.append(OpenRisk(first.underlying, first.sector, self.position_max_loss.get(pid, 0.0)))
        return out


def _parse_meta(tx: dict) -> dict:
    return tx.get("meta") or {}


class PaperPortfolio:
    def __init__(self, store: Store, category: Category, risk: RiskManager | None = None,
                 fills: FillModel | None = None):
        if category not in CATEGORIES:
            raise ValueError(f"Unknown portfolio category {category}")
        self.store, self.category = store, category
        self.risk = risk or RiskManager()
        self.fills = fills or FillModel()

    # ---- state ----------------------------------------------------------
    def state(self) -> PortfolioState:
        st = PortfolioState(self.category, 0.0, 0.0)
        for tx in self.store.transactions(self.category):
            st.cash += tx["cash_delta"]
            st.fees += tx["fees"] or 0.0
            if tx["action"] == "DEPOSIT":
                st.deposits += tx["cash_delta"]
                continue
            pid, inst, meta = tx["position_id"], tx["instrument"], _parse_meta(tx)
            legs = st.holdings.setdefault(pid, {})
            if tx["action"] == "OPEN":
                st.position_max_loss[pid] = meta.get("position_max_loss", 0.0)
                legs[inst] = Holding(inst, tx["underlying"], meta["kind"], meta["strike"],
                                     date.fromisoformat(meta["expiry"]), tx["quantity"], tx["price"], meta["sector"])
            elif tx["action"] in ("CLOSE", "EXPIRE"):
                h = legs.pop(inst)
                st.realized_pnl += (tx["price"] - h.avg_price) * h.quantity * 100 - (tx["fees"] or 0.0)
                if not legs:
                    st.holdings.pop(pid)
                    st.position_max_loss.pop(pid, None)
        # opening fees are included in realized P/L once the position is closed
        for tx in self.store.transactions(self.category):
            if tx["action"] == "OPEN" and tx["position_id"] not in st.holdings:
                st.realized_pnl -= tx["fees"] or 0.0
        return st

    def deposit(self, amount: float) -> None:
        if amount <= 0:
            raise ValueError("Deposit must be positive")
        self.store.append_tx(portfolio=self.category, action="DEPOSIT", cash_delta=amount, fees=0.0,
                             meta={"note": "hypothetical paper capital"})

    def equity(self, marks: dict[str, float] | None = None) -> float:
        """Cash plus liquidation value of holdings using provided per-share marks
        (instrument -> price). Unmarked holdings are valued at entry price and
        reported by ``unmarked``."""
        st = self.state()
        val = st.cash
        for legs in st.holdings.values():
            for h in legs.values():
                px = (marks or {}).get(h.instrument, h.avg_price)
                val += px * h.quantity * 100
        return val

    # ---- trading (simulated) -------------------------------------------
    def open(self, legs: list[tuple[OptionQuote, int]], sector: str, today: date,
             tags: dict | None = None) -> tuple[str, RiskDecision]:
        """Open a multi-leg paper position. ``legs`` = [(quote, signed qty)].
        Runs the Risk Manager first; a veto raises RiskVeto and nothing is recorded."""
        if not legs:
            raise ValueError("No legs")
        underlying = legs[0][0].underlying
        priced = [(q, n, self.fills.price(q, buying=n > 0)) for q, n in legs]
        pos = Position([Leg(q.kind, n, p, q.strike, q.expiry, q.iv) for q, n, p in priced])
        st = self.state()
        equity = self.equity()
        dte = min((q.expiry - today).days for q, _ in legs)
        decision = self.risk.evaluate(
            pos, underlying, sector, equity, st.open_risk(), dte=dte,
            spread_pcts=[q.spread_pct for q, _ in legs if q.spread_pct is not None],
            open_interests=[q.open_interest for q, _ in legs if q.open_interest is not None],
        )
        if not decision.approved:
            audit("paper.vetoed", {"portfolio": self.category, "underlying": underlying, **decision.as_dict()})
            raise RiskVeto(decision)
        cost = pos.net_premium
        fees = sum(abs(n) for _, n in legs) * self.fills.fee_per_contract
        # Buying power: the cash debit plus, for credit structures, collateral equal to max loss.
        needed = max(cost, 0) + fees + (decision.max_loss if cost < 0 else 0)
        if needed > st.cash + 1e-9:
            raise FillError(f"Insufficient paper buying power: need ${needed:,.2f}, have ${st.cash:,.2f}")
        pid = f"{underlying}-{uuid.uuid4().hex[:8]}"
        for q, n, p in priced:
            self.store.append_tx(
                portfolio=self.category, action="OPEN", position_id=pid, instrument=q.occ_symbol,
                underlying=underlying, quantity=n, price=p, fees=abs(n) * self.fills.fee_per_contract,
                cash_delta=-(n * p * 100) - abs(n) * self.fills.fee_per_contract,
                meta={**(tags or {}), "kind": q.kind, "strike": q.strike, "expiry": q.expiry.isoformat(), "sector": sector,
                      "quote_bid": q.bid, "quote_ask": q.ask, "quote_as_of": q.provenance.as_of.isoformat(),
                      "data_label": q.provenance.label, "position_max_loss": decision.max_loss},
            )
        audit("paper.open", {"portfolio": self.category, "position_id": pid, "max_loss": decision.max_loss})
        return pid, decision

    def position_tags(self, position_id: str) -> dict:
        for tx in self.store.transactions(self.category):
            if tx["action"] == "OPEN" and tx["position_id"] == position_id:
                return tx.get("meta") or {}
        return {}

    def closed_positions(self) -> list[dict]:
        """One row per fully closed position: tags, open/close dates, P/L incl. fees."""
        txs = self.store.transactions(self.category)
        by: dict[str, list[dict]] = {}
        for tx in txs:
            if tx["position_id"]:
                by.setdefault(tx["position_id"], []).append(tx)
        st = self.state()
        out = []
        for pid, rows in by.items():
            if pid in st.holdings:
                continue
            opens = [r for r in rows if r["action"] == "OPEN"]
            closes = [r for r in rows if r["action"] in ("CLOSE", "EXPIRE")]
            if not opens or not closes:
                continue
            out.append({"position_id": pid, "tags": opens[0].get("meta") or {}, "opened": opens[0]["ts"],
                        "closed": max(r["ts"] for r in closes), "pnl": sum(r["cash_delta"] for r in rows),
                        "max_loss": (opens[0].get("meta") or {}).get("position_max_loss")})
        return out

    def close(self, position_id: str, quotes: dict[str, OptionQuote]) -> float:
        st = self.state()
        legs = st.holdings.get(position_id)
        if not legs:
            raise ValueError(f"No open position {position_id}")
        missing = [i for i in legs if i not in quotes]
        if missing:
            raise FillError(f"Missing quotes for {missing}; cannot close at an invented price")
        total = 0.0
        for inst, h in list(legs.items()):
            p = self.fills.price(quotes[inst], buying=h.quantity < 0)
            fee = abs(h.quantity) * self.fills.fee_per_contract
            delta = h.quantity * p * 100 - fee
            total += delta
            self.store.append_tx(portfolio=self.category, action="CLOSE", position_id=position_id, instrument=inst,
                                 underlying=h.underlying, quantity=-h.quantity, price=p, fees=fee, cash_delta=delta,
                                 meta={"quote_bid": quotes[inst].bid, "quote_ask": quotes[inst].ask})
        audit("paper.close", {"portfolio": self.category, "position_id": position_id})
        return total

    def settle_expired(self, today: date, closes: dict[str, float]) -> list[str]:
        """Settle legs whose expiry has passed at intrinsic value of the
        underlying's closing price on expiry. Never leaves an expired contract
        open. Skips (and reports) legs whose underlying close is missing."""
        st = self.state()
        settled, missing = [], []
        for pid, legs in st.holdings.items():
            for inst, h in list(legs.items()):
                if h.expiry >= today:
                    continue
                S = closes.get(h.underlying)
                if S is None or not math.isfinite(S):
                    missing.append(inst)
                    continue
                v = intrinsic(h.kind, S, h.strike)  # type: ignore[arg-type]
                self.store.append_tx(portfolio=self.category, action="EXPIRE", position_id=pid, instrument=inst,
                                     underlying=h.underlying, quantity=-h.quantity, price=v, fees=0.0,
                                     cash_delta=h.quantity * v * 100,
                                     meta={"underlying_close": S, "note": "cash-settled at intrinsic (simplified exercise/assignment)"})
                settled.append(inst)
        if missing:
            audit("paper.settle_missing_data", {"portfolio": self.category, "instruments": missing})
        return settled
