# TORC multi-pod system: audit and implementation plan

Status: **waiting for Susy's approval. No code has been written.**
Spec: "Multi-Pod Strategy System" (the spec says Axiom; the project is TORC and the assistant is Novum).
Date: 2026-12-19.

## In plain words

TORC already has most of the plumbing the pods need: free Yahoo data, a nightly
option-chain recorder, a pricing and Greeks engine, paper fills at bid/ask, an
append-only database, and a per-trade risk check. The plan adds one new folder,
`options_analyst/pods/`, that builds the four pods, the portfolio risk manager,
a pod-aware paper book, the lifecycle manager, the allocator and one daily
command, `python -m options_analyst.cli pods run`. Existing features keep working
unchanged; the new code only adds tables and commands.

The biggest gaps are data: there is no earnings calendar, no analyst-coverage,
market-cap, government-contract or index-change feed, and no paid historical
option chains. Those parts get clearly marked stubs, and the pods that need them
skip trades rather than guess.

---

## 1. Repository audit

| Area | What exists today | Reuse for pods |
|---|---|---|
| Language and framework | Python 3.11, FastAPI web app (`api.py`, `web/index.html`), CLI in `cli.py` | Same; new `pods` CLI command |
| Data models | `data/models.py` (pydantic): `Quote`, `OptionQuote` (bid, ask, IV, Greeks, OI, volume, multiplier), `PriceHistory`, `Provenance` with `as_of` / `ingested_at` / `available_at` | Reused as the market-data layer of the snapshot |
| Providers | `YahooProvider` (default, free, unofficial, delayed), `TradierSandboxProvider` (read-only, needs token), `FixtureProvider` (synthetic, labelled) behind one `MarketDataProvider` interface; `config.make_provider` picks one | Snapshot calls the same provider; no new provider |
| Safety | `safety.py`: GET-only allowlisted client, production broker hosts refused, and `tests/test_safety.py` scans the code for order-placement code | Kept as is; pods add no network code and no order code |
| Pricing | `engine/pricing.py` (Black-Scholes, American tree, implied vol), `engine/payoff.py` (`Position`, `Leg`, max loss, breakevens, aggregate Greeks), `engine/stats.py` (realized vol, expected move, max drawdown) | Max loss, portfolio Greeks, realized vol |
| Data quality | `data/quality.py`: stale, future timestamp, crossed market, missing quote, wide spread, odd multiplier | Snapshot validation and stale-quote check |
| Persistence | `store.py`: SQLAlchemy on SQLite (`var/options_analyst.db`), Postgres by `OA_DATABASE_URL`; append-only `paper_transactions` and `market_snapshots`; `audit.py` JSON-lines log | New append-only tables in the same database |
| Paper trading | `paper.py`: three books (LABORATORY, PROBATION, APPROVED) rebuilt from the transaction log; `FillModel` buys at ask + slippage, sells at bid − slippage, fee per contract, refuses to fill without a quote; expired legs cash-settled at intrinsic | `FillModel` rules reused; a new pod book adds pod tags, idempotency, assignment and stock legs (see conflict C2) |
| Risk | `risk.py`: per-idea checks (max loss ≤ 1–2% of equity, aggregate open risk 5%, ticker 2%, sector 3%, DTE 14–120, spread, OI, no naked shorts) approve or veto | `has_naked_short` and max-loss logic reused inside the new portfolio risk manager (see C3) |
| Strategy lifecycle | `lab/registry.py`: Strategy Lab states (proposed → development → validation → probation → awaiting_approval → approved, suspended, retired); suspended strategies never reactivate automatically | Kept separate (see C4) |
| Backtesting | `lab/backtest.py` and `lab/modeled.py`: daily simulation on MODELED option prices (Black-Scholes from free price history), labelled MODELED_ESTIMATE | Not used for pod backtests: modeled prices are not historical chains (spec §9) |
| Historical chains | `recorder.py` saves the real chain every night to `var/chains/<date>/<SYMBOL>.jsonl.gz` (14–120 DTE); `lab/live.py` and `intel/flow.py` read it | Becomes the daily snapshot store and the backtest data source |
| Flow | `intel/flow.py`: volume, OI, put/call ratios, unusual contracts (volume > k × OI), volume vs recorded baseline; says plainly that free chains have no trade direction | Flow pod builds on it |
| Events | `events.py` + `data_seed/events.csv`: FOMC and CPI dates; earnings shown as UNKNOWN | Event exits for macro dates; earnings is a gap |
| Insider data | `intel/news.py`: count of SEC Form 4 filings per ticker (needs `OA_SEC_USER_AGENT`); counts filings, cannot tell buys from sells | Neglected pod input, labelled as counts only |
| Config | Environment variables read into `config.Settings` (`.env` git-ignored); JSON files in `data_seed/` for scorecard and news feeds | Pod settings in one JSON file, `data_seed/pods.json` |
| Tests | pytest, 123 tests; 122 pass. The one failure (`test_weekly_briefing_has_news_digest`) is date-dependent and fails on `main` too | Same framework, small fixed datasets |
| Trading Journal (PR 6, open) | `journal/` package: manual single-leg trades grouped into named "pods", per-pod Excel workbooks plus a Master workbook with daily P&L | Pod results exported into the same workbook format (see C5) |

### Historical options data

- No paid historical chains (ThetaData / Massive were declined, BLOCKERS B2).
- The only real history is what the nightly recorder has saved on Susy's computer
  since it started. This build environment has none, so the backtest can only be
  tested on small fixed files here.
- Conclusion (spec §9): build the backtest so it runs on recorded chains as they
  accumulate; forward paper trading is the main evaluation for now.

---

## 2. Conflicts with the existing system (need a yes or a change)

**C1. Settings live in a JSON file.** The spec has far more settings than the
environment-variable approach handles well. Proposal: `data_seed/pods.json` (like
`scorecard.json`), path overridable with `OA_PODS_CONFIG`, loaded into typed
dataclasses with validation. No new dependency.

**C2. A new pod book instead of changing `paper.py`.** The existing book has no
pod field, no duplicate-run protection, no stock legs from assignment, and its
category column is 16 characters. Changing it would risk the Strategy Lab's
probation. Proposal: a new `pods/book.py` with its own append-only table that
reuses the same fill rules, and leave `paper.py` untouched.

**C3. A second, portfolio-level risk manager.** The existing `RiskManager` judges
one idea at a time and only approves or vetoes. The spec needs batch evaluation,
resizing, Greeks limits, correlation, a drawdown breaker and always-allowed
closes. Proposal: `pods/risk.py` (`PortfolioRiskManager`) that calls the existing
naked-short and max-loss checks, so the "never sell naked" rule is the same code.
Its default limits start from today's caps (1% normal / 2% maximum loss per trade,
2% per ticker, 5% total open risk), which are tight for four pods: with $100,000
that is at most $5,000 of total open max loss. All configurable.

**C4. Pod lifecycle is separate from the Strategy Lab.** The Lab's rule is that a
suspended strategy never comes back automatically, and its "probation" means
pre-approval testing. The spec's pods move automatically from paused to probation
to active. Proposal: pods get their own lifecycle table and manager; the two
systems don't share states. Pod "probation" is documented as the spec's meaning.

**C5. Journal integration.** The journal (PR 6) logs single-leg manual trades;
pods trade multi-leg spreads automatically. Proposal: merge PR 6 first, then after
each daily run export one workbook per pod (`var/journal/pods/Pod-Volatility.xlsx`
and so on) plus their lines in `Master.xlsx`, reusing the journal's Excel writer
and statistics. Automated pod trades are written one row per position (structure,
legs, entry and exit, P&L, exit reason), are read-only in the journal, and pod
names are reserved so manual pods can't clash with them.

**C6. Earnings dates.** There is no earnings source (BLOCKERS B4). The volatility
pod must avoid earnings and the events pod depends on it. Proposal: add an
optional earnings-date lookup through yfinance (free, unofficial, same caveats as
the rest of Yahoo), labelled with its source. Until it is verified on Susy's
computer: the volatility pod trades only ETFs and tickers with a known earnings
date outside the trade window, and the events pod stays in incubation producing
no signals.

**C7. Visual design.** Another thread is redoing the dashboard's look. The pods
work adds read-only API endpoints and a Markdown daily report, and leaves the
dashboard alone until the redesign lands.

---

## 3. Architecture and interfaces

```
              one snapshot per run (quotes, chains, history, timestamp)
                                     │
   ┌──────────────┬──────────────┬───┴──────────┬──────────────┐
   │ Volatility   │ Flow         │ Neglected    │ Events       │  pods: own config, signals,
   │ pod          │ pod          │ pod          │ pod          │  positions, P&L, state
   └──────┬───────┴──────┬───────┴──────┬───────┴──────┬───────┘
          │ open and close proposals (same data structures)
          ▼
   lifecycle manager routes: active / probation ──► portfolio risk manager ──► main paper book
                             incubating / paused ──► that pod's shadow book (no risk-manager capital)
                                     │
   expirations ► mark to market ► scorecards ► lifecycle transitions ► allocator (monthly) ► daily report ► journal export
```

### Standard data structures (`pods/models.py`, frozen dataclasses)

- `OptionLeg`: occ symbol, underlying, call/put/stock, strike, expiry, signed quantity, multiplier.
- `Signal`: pod, ticker, score, direction or "uncertain", reasons, inputs used, snapshot time.
- `TradeProposal`: proposal key (deterministic hash, for duplicate protection), pod, ticker, structure, legs, quantity, estimated max loss and max profit, estimated debit or credit at bid/ask, exit plan, signal reference.
- `CloseProposal`: pod, position id, reason (profit target, stop loss, time exit, event exit, expiry), `reduces_risk` flag.
- `RiskDecision`: proposal key, outcome (approved, reduced, rejected), original and approved quantity, specific reason, the limit values checked.
- `Fill`: book, pod, position id, leg, side, quantity, price, quote bid/ask, commission, slippage, snapshot timestamp, run id.
- `PodPosition`: pod, book, position id, legs, entry fills, exit plan, open date.

### Pod interface (`pods/base.py`)

```python
class Pod(ABC):
    name: str
    config: PodConfig            # thresholds, risk_rules, exit_rules
    def universe(self, data: PodData) -> list[str]: ...
    def signals(self, data: PodData) -> list[Signal]: ...
    def build_trades(self, signals: list[Signal], data: PodData) -> list[TradeProposal]: ...
    def manage_positions(self, positions: list[PodPosition], data: PodData) -> list[CloseProposal]: ...
```

`PodData` is a read-only view of the snapshot plus that pod's own positions only,
so a pod cannot see another pod's signals or positions. Shared exit logic
(profit target, stop, time exit, event exit) lives in `pods/exits.py`; every
pod's config must define all four, and the time exit always fires before expiry.

### Paper book (`pods/book.py`)

- Append-only `pod_transactions` table; every row has book (`main` or `shadow:<pod>`), pod, position id, run id, snapshot timestamp.
- Fills: buy at ask, sell at bid, each leg priced on its own; commission and slippage from config; no fill without a quote; no midpoint.
- Duplicate protection: a `pod_runs` table keyed by trading day plus a unique proposal key; running the same day twice changes nothing.
- Expiration: legs settled at intrinsic using the underlying close; in-the-money shorts assigned and longs exercised into a stock position, which is sold or bought back at the next run at bid/ask. Early-assignment warnings for in-the-money shorts before an ex-dividend date where the dividend date is known.
- Daily marks in `pod_marks`; state and history rebuilt from transactions.
- Shadow books get their own notional capital (default $25,000 each, configurable) and are invisible to the main risk manager.

### Portfolio risk manager (`pods/risk.py`)

Evaluates the whole day's batch of main-book proposals against the combined
book: aggregate delta and vega (with the ×100 multiplier), per-ticker exposure,
per-trade and portfolio max loss, buying power, rolling correlation of pod
returns, drawdown circuit breaker, stale or missing data. It shrinks quantity
first, never changes strikes or structure, rejects if still over, and always
allows closes that only reduce risk. Every decision is stored with its reason.

### Lifecycle (`pods/lifecycle.py`)

States incubating, active, paused, probation, stored in `pod_lifecycle_events`.
All four pods start incubating. `pods promote <pod>` is the only way to active
from incubating and is logged. Automatic: drawdown breach → paused; shadow book
recovers 50% of the drawdown from its low → probation; 30 trading days clean →
active; another breach → paused.

### Allocator (`pods/allocator.py`)

Monthly risk parity on pod daily returns (inverse volatility, with correlations
once there are enough overlapping days), a three-month Sharpe tilt, 10% minimum
and 40% maximum, the remainder left as cash, probation pods at half weight,
incubating and paused pods at zero. Pods with too little history get a capped
default weight, never a high one. Each reallocation stored with old weights, new
weights and the reason. It also runs right after a promotion so a newly active
pod gets capital.

### Daily run (`pods/runner.py`, `cli.py pods run`)

The 15 steps in spec §8. The snapshot is captured once through the existing
recorder (so it is also saved to `var/chains/`), checked for staleness and
trading day, and passed to every step; trading is skipped with a reason if it
fails. Report saved as Markdown and JSON in `var/pods/reports/<date>.*`.

### Backtest (`pods/backtest.py`)

Replays recorded days in order through the same runner with a historical
snapshot source that only exposes data available on that day. Training,
validation and out-of-sample date ranges set in config; out-of-sample can't be
used for tuning. Reports per pod and combined. Refuses modeled or synthetic
chains as evidence.

---

## 4. Data availability by pod

| Pod | Available now | Missing (stub, no fabricated signals) |
|---|---|---|
| Volatility | IV from chains, realized vol from history, FOMC/CPI dates | Earnings dates (C6); Yahoo IV can be stale on illiquid strikes, so quality checks filter |
| Flow | Volume, OI, unusual-contract rule, recorded volume baseline once the recorder has history | Trade direction (always flagged "uncertain"); per-contract volume history until enough days are recorded |
| Neglected | OI, spreads, IV vs realized, quiet-chain activity, Form 4 filing counts | Market cap and analyst coverage (yfinance `info` has both, unofficial; needs approval like C6), insider *buy* clusters, government contracts, index additions: stubs that return "no data" |
| Events | ATM straddle price for the implied move | Earnings dates and past earnings dates for historical moves (C6) |

Each stub lives in `pods/integrations/` with a clear name, returns "unavailable"
and shows in the daily report's missing-data section.

---

## 5. Files

New:
- `options_analyst/pods/__init__.py`, `models.py`, `base.py`, `config.py`, `snapshot.py`, `book.py`, `exits.py`, `risk.py`, `scorecard.py`, `lifecycle.py`, `allocator.py`, `runner.py`, `report.py`, `backtest.py`, `journal_export.py`
- `options_analyst/pods/strategies/volatility.py`, `flow.py`, `neglected.py`, `events.py`
- `options_analyst/pods/integrations/earnings.py`, `fundamentals.py`, `catalysts.py`
- `data_seed/pods.json`
- `tests/test_pods_*.py` (models, book, exits, risk, lifecycle, allocator, runner, each pod, backtest) with fixed fixture data under `tests/fixtures/pods/`
- `docs/pods-progress.md`

Modified (additions only):
- `store.py`: new tables `pod_runs`, `pod_transactions`, `pod_marks`, `pod_risk_decisions`, `pod_lifecycle_events`, `pod_allocations`
- `cli.py`: `pods run | status | promote | report | backtest`
- `api.py`: read-only `GET /api/pods/...` endpoints
- `data/yahoo.py`: optional earnings dates, market cap and analyst count, only if C6 is approved
- `journal/excel.py` or `journal/book.py`: hook for pod rows, only after PR 6 merges
- README, ARCHITECTURE, DATA_SOURCES, BLOCKERS, DECISIONS, CHANGELOG

No new dependencies (scipy, already installed, covers the allocator math).

---

## 6. Sequence (spec §11), each finished and tested before the next

1. Audit, plan, progress file (this document).
2. Common data structures, pod interface, config loader.
3. Paper book with fills, duplicate protection, expiration and assignment.
4. Volatility pod with exit rules.
5. Portfolio risk manager.
6. Daily run, volatility pod end to end (incubating → shadow book; promoted → main book).
7. Lifecycle manager.
8. Allocator.
9. Flow pod. 10. Neglected pod. 11. Events pod.
12. Backtest and reporting, plus the journal export.

Work goes on one branch with one pull request per milestone or two, so each can
be reviewed and merged on its own.

---

## 7. Decisions needed from Susy

1. Approve the plan as written, including conflicts C1–C7.
2. Merge PR 6 (Trading Journal) before milestone 12 so pods can export into it.
3. Allow the optional yfinance earnings, market-cap and analyst-count lookups (C6),
   labelled unofficial, or leave them as stubs.
4. Keep the default risk caps from today's risk manager (tight: $5,000 total open
   max loss on $100,000), or set looser pod defaults now.
