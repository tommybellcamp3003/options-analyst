# Architecture (Phases 1-2)

```
options_analyst/
  engine/            Financial Calculation Engine (spec 9E) - pure, deterministic, no I/O
    pricing.py       Black-Scholes-Merton (with dividend yield), Greeks, IV solver, CRR American binomial
    payoff.py        Multi-leg positions: payoff, max profit/loss, breakevens, scenarios, position Greeks
    stats.py         historical vol, expected move, risk sizing, SMA, max drawdown
  safety.py          Paper-only network guard: GET-only, host + path allowlist, blocks order/account paths
  audit.py           Append-only JSONL audit log
  data/
    models.py        Typed records with provenance (source, label, as_of, ingested_at, available_at)
    providers.py     MarketDataProvider interface; TradierSandboxProvider; FixtureProvider (SYNTHETIC)
    quality.py       Data Quality Controller (spec 9B): stale, future timestamps, crossed/wide markets, bad IV...
  ingest.py          Pull quote/history/chain per symbol, quality-check, store snapshot
  store.py           SQLAlchemy store: market_snapshots + paper_transactions (append-only)
  risk.py            Risk Manager (Agent 11): deterministic veto
  paper.py           Three independent paper portfolios rebuilt from the transaction log
  events.py          Events Calendar (Agent 13) from sourced seed CSV
  regime.py          Basic rule-based Regime Detector (Agent 12)
  config.py          Settings from environment / .env
  data/yahoo.py      Yahoo Finance provider (yfinance), default data source
  data/history.py    FRED + Stooq downloaders and immutable raw download cache (var/raw)
  recorder.py        Nightly option-chain recorder (var/chains/<date>/<SYM>.jsonl.gz)
  lab/
    strategies.py    Frozen strategy specs, signals, Inventor hypothesis library
    modeled.py       MODELED_ESTIMATE option prices from free history (IV + spread models)
    backtest.py      Event-driven Backtester (next-day entry, bid/ask fills, window purge)
    metrics.py       Scorecard metrics and equity curve
    skeptic.py       DSR, PBO (CSCV), block bootstrap, hard gates
    registry.py      Versions, experiments, append-only ledger, state machine, holdout lock
    pipeline.py      CIO pipeline: dev grid, walk-forward, Refiner, OOS, holdout
    live.py          Paper probation, owner approval, Setup Scanner, Why Explainer
  journal/           Trading Journal: pods + trades (book.py), pure stats (stats.py), Excel writer (excel.py)
  cli.py             Command line (record, lab, holdout, probation, approve, scan, ledger)
  api.py             FastAPI routes
  web/index.html     Minimal dashboard (no build step, no third-party scripts)
data_seed/events.csv FOMC (federalreserve.gov) and CPI (bls.gov) dates with sources
```

## Data flow

Provider (Tradier sandbox or SYNTHETIC fixture) → `safety.SafeClient` (only
path to the network) → typed records with provenance → `quality` checks →
`store` snapshot → API → dashboard. Paper trades: chain quote → `FillModel`
(bid/ask + slippage + fees) → `RiskManager.evaluate` (veto stops everything) →
append-only `paper_transactions` → state rebuilt on read.

## Key design choices

See [DECISIONS.md](DECISIONS.md). In short: Python + FastAPI + Pydantic +
SciPy as specified; SQLite by default with the same code running on
PostgreSQL; a no-build HTML dashboard for Phase 1 with Next.js deferred.
