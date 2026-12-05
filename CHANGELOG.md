# Changelog

## 0.1.0 - 2026-12-05 - Phase 1 Foundation
- Financial Calculation Engine: Black-Scholes-Merton with dividends, Greeks, IV solver, American binomial; multi-leg payoff, max profit/loss, breakevens, 2/4/8-week scenarios, sizing.
- Paper-only safety guard (GET-only allowlist, order/account paths blocked, production host refused) and append-only audit log.
- Market data: provider interface, Tradier sandbox adapter (mock-tested), labelled SYNTHETIC fixture provider, Data Quality Controller, ingestion with timestamped snapshots.
- Risk Manager with spec limits and naked-short prohibition.
- Three independent paper portfolios with bid/ask fills, slippage, fees and expiry settlement.
- Events calendar seeded from federalreserve.gov (FOMC) and bls.gov (CPI); rule-based regime detector.
- FastAPI backend and minimal dashboard: Command Center, Watchlist, Trade Ideas (NO QUALIFYING SETUPS), Options Calculator, Paper Portfolios, Events, Audit.
- 69 tests.

## 0.2.0 - 2026-12-05 - Phase 2 Strategy Lab (free data)
- Yahoo Finance provider (default), FRED volatility indexes, Stooq fallback, raw download cache.
- Nightly option-chain recorder (immutable gzip JSONL) and CLI.
- Modeled option chains with labelled estimates; event-driven backtester with bid/ask fills and window purging.
- Skeptic: Deflated Sharpe, PBO (CSCV), block bootstrap, 2x cost stress, random-entry benchmark, parameter stability, profit concentration.
- Registry with state machine, role permissions, duplicate/renamed-failure refusal, synthetic-data promotion block, one-time owner-authorized holdout.
- Librarian WINNERS/LOSERS ledger (append-only), Refiner (bounded), CIO pipeline.
- Paper probation, owner approval flow, Setup Scanner with deterministic Why explanations.
- Dashboard: Strategy Lab, Winners/Losers, live Trade Ideas, recorder status.
- 97 tests.
