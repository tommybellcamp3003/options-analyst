# Roadmap (spec §31; each phase needs owner authorization before the next)

## Phase 1 - Foundation ✅
Calculation engine, calculator, paper-only safety, providers + quality checks,
ingestion, Risk Manager, paper accounting, events, basic regime, dashboard.

## Phase 2 - Strategy Lab ✅ built (free-data edition, awaiting sign-off)
Inventor library, Backtester (modeled chains, bid/ask fills, purge at window
edges), walk-forward, PBO, Deflated Sharpe, bootstrap, cost stress,
random-entry benchmark, Refiner (bounded), Librarian ledger, registry with
state machine + role permissions, protected holdout, provisional scorecard,
three portfolios, paper probation, owner approval, Setup Scanner,
deterministic Why Explainer, nightly chain recorder, dashboard pages.

Next inside Phase 2 once data exists:
- Calibrate the modeled IV/spread assumptions against recorded chains.
- Backtest directly on recorded chains when enough history accumulates.
- AI-assisted Inventor (proposals only, registered like any other hypothesis).

## Phase 3 - Intelligence (free sources only) ✅ built, awaiting sign-off
- News Scout: Fed/BLS/SEC RSS, CNBC/NYT/WSJ headline RSS, Yahoo ticker news, SEC EDGAR filings (with OA_SEC_USER_AGENT); deduped, labelled official/filing/reported, observed_at stored.
- Flow Scout: volume, put/call (volume and OI), unusual volume vs OI, baseline from recorder files; no intent claims.
- Sentiment Gauge 0-100: StockTwits tags + transparent headline lexicon, confidence by sample size, chatter spikes vs archived baseline.
- Feature archive (append-only, point-in-time) and forward-return check (IC, hit rate, N>=60 gate).
- Editor morning briefing (FACT / REPORTED / READING) and deterministic Why Explainer.
- Not done: LLM-written commentary (deliberately deferred: numbers stay deterministic), Quiver (needs a paid plan), X/Reddit (no free API), earnings calendar (B4).

## Phase 4 - Advanced
Strategy Health Monitor, Weekly Review, portfolio correlations/allocation,
stress tests, Agent Control Center, Next.js UI.
