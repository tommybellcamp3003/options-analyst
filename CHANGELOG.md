# Changelog

## Unreleased - 2026-12-19 - Free macro data and daily automation
- Risk-free rate now comes from the US Treasury 3-month bill (home.treasury.gov) instead of a fixed 4%; `OA_RISK_FREE_RATE` still overrides. Shown as `rate_source` in /api/status.
- VIX term structure (Cboe VIX9D, VIX, VIX3M): shape and plain-English reading on the Command Center regime card and in briefings; the VIX level now feeds the HIGH_FEAR regime rule.
- Self-refreshing data: rate, VIX files and earnings dates are re-downloaded when older than 12 hours; failures fall back to the last saved copy.
- Positioning (descriptive only): FINRA daily short volume for the universe and CFTC weekly futures positioning, on new Command Center cards, in briefings and at /api/positioning.
- New `daily` CLI command runs the whole after-close routine; `scripts/schedule_daily_windows.ps1` schedules it in Windows Task Scheduler.

## Unreleased - 2026-12-19 - Live data sources
- Tradier sandbox adapter verified against the live sandbox (quotes, expirations, chains with IV and Greeks).
- Earnings dates from Finnhub's free calendar (`FINNHUB_API_KEY`): one call per universe stock, cached 12 hours, labelled ESTIMATED, failures fall back to UNKNOWN. Closes blocker B4.
- Safety allowlist: `finnhub.io` calendar path only.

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

## 0.3.0 - 2026-12-06 - Phase 3 Market Intelligence (free sources)
- News Scout: Fed/BLS/SEC RSS, CNBC/NYT/WSJ headline RSS, Yahoo ticker news, SEC EDGAR filings; deduped, labelled official/filing/reported, point-in-time archive.
- Flow Scout: option volume, put/call ratios, unusual volume vs open interest, recorder-based baseline.
- Sentiment Gauge 0-100 (StockTwits tags + transparent headline lexicon) with confidence and chatter spikes.
- Append-only feature archive and forward-return check (IC, hit rate, N>=60).
- Editor morning briefing and Why Explainer (FACT / REPORTED / READING).
- Dashboard: Market Intelligence and Morning Briefing tabs. CLI: news, briefing, features.
- 113 tests.

## 0.3.1 - 2026-12-08 - Fixes from review
- Removed the WSJ Markets RSS feed: it has been frozen at 27 Jan 2025, so its old headlines would have shown up as new.
- News Scout skips feed and Yahoo items published more than 14 days ago (dead feeds can no longer pose as today's news).
- `/api/regime` returns UNCERTAIN with a DATA UNAVAILABLE note instead of a server error when price data is down, so the Command Center still loads.
- Yahoo answers are cached for 5 minutes (`OA_YAHOO_CACHE_SECONDS`) and requests are spaced 0.3s apart (`OA_YAHOO_MIN_INTERVAL`). A 12-ticker briefing drops from about 121 Yahoo requests to about 72, and a second briefing or dashboard refresh within 5 minutes makes none.
- News feeds are requested with a standard browser User-Agent; bls.gov refuses the default python-httpx one. SEC keeps its required contact User-Agent.
- 123 tests.

## Unreleased - News digest in the morning briefing
- Briefing now opens with **Top stories**, **Market moves** (with a "vs usual swing" measure), **What to watch** (FOMC, CPI, jobs, monthly/quarterly options expiration, earnings, each with a plain-English note on what it usually means for option prices), **Worth a look today** (rule-based readings) and **News by ticker**.
- Two editions: **Today** (last 24h of news, 72h on Mondays; events through the next trading day) and **This week** (last 7 days; next 7 days).
- Dashboard: Today / This week choice, collects fresh news before building, clickable headline links, Download (.md). API `POST /api/intel/briefing?scope=day|week&collect_news=true`; CLI `briefing --week --collect`.

## 0.4.0 - 2026-12-19 - Trading Journal
- Trading Journal tab: log, close, edit and delete your own option trades, grouped into pods with their own starting balances.
- Per-trade fields: date, ticker, call/put, side, strike, expiration, entry/exit price, contracts, fees, P/L $ and %, delta and IV at entry (read from the chain when logged the same day), planned stop and target, plan followed, setup type, app grade, time held, rules broken and their cost.
- Excel workbooks rebuilt after every change: one per pod and a Master with daily P&L by pod. Sheets: Summary, Trade Log, Daily, Weekly, Monthly, Setups, Rules Broken.
- Weekly/monthly totals: P/L, running balance, win rate, average winner vs loser, biggest drawdown, best/worst setup, rules broken and cost.
- API under /api/journal, CLI `journal` command, openpyxl dependency.

## Unreleased - One-click launcher
- `start-windows.bat` and `start-mac.command`: double-click to set up on first run (virtual environment + install), reinstall automatically when `pyproject.toml` changes, start the dashboard and open it in the browser.
- `python -m options_analyst.launch`: starts the server on 127.0.0.1 only, from the project folder, and opens the browser when ready; if already running, it just opens the tab.
- Beginner setup steps in the README.

## Unreleased - Automatic updates on launch
- The start files check GitHub for a newer version of `main` every time they run, download it, and restart themselves so the new launcher and any new packages are used straight away. No more re-downloading the ZIP.
- `options_analyst/updater.py` (standard library only): replaces only files that came from GitHub, removes files that were dropped upstream, and never touches `.env`, `var/`, `.venv/` or `.git/`. Offline or on any error it carries on with the version on disk and retries next time. `TORC_NO_UPDATE=1` switches it off; git clones are skipped.
