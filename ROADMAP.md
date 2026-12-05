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

## Phase 3 - Intelligence (free sources only)
News Scout (Fed, BLS, SEC EDGAR, company releases, public headline feeds),
Flow Scout (Quiver if a plan is added; otherwise volume/OI from recordings),
Editor (on-demand briefing), Sentiment Gauge, LLM Why Explainer. Each feature
archived point-in-time and proven out-of-sample before it influences decisions.

## Phase 4 - Advanced
Strategy Health Monitor, Weekly Review, portfolio correlations/allocation,
stress tests, Agent Control Center, Next.js UI.
