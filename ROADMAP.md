# Roadmap (spec §31; each phase needs owner authorization before the next)

## Phase 1 - Foundation ✅ built (awaiting sign-off)
Repository, architecture, DB, provider interfaces, basic ingestion, quality
checks, calculation engine, calculator, minimal dashboard, paper accounting,
Risk Manager, events, basic regime, sandbox restrictions, labeled fixtures.

Remaining Phase 1 items once a token is available: verify Tradier sandbox
ingestion end to end (B1); earnings dates (B4); VIX for regime (B5).

## Phase 2 - Strategy Lab
CIO, orchestrator, Inventor, Backtester (event-driven, realistic fills,
2018-2022 development), Skeptic (Deflated Sharpe, PBO, block bootstrap,
purged CV, cost stress), Refiner, Librarian (WINNERS/LOSERS ledger,
append-only), benchmarks, Paper Execution Auditor, registry, budgets,
walk-forward, protected holdout, scorecard, three portfolios wired to
strategies, approval flow, Setup Scanner. Requires B2 and B3.

## Phase 3 - Intelligence
News Scout, Flow Scout (Quiver), Editor (on-demand 2-minute briefing),
Sentiment Gauge (0-100 with confidence), Why Explainer, intelligence
dashboard. Each feature must be archived point-in-time and proven out-of-sample
before influencing decisions.

## Phase 4 - Advanced
Strategy Health Monitor, Weekly Review, portfolio correlations/allocation/
attribution, stress tests, Agent Control Center, remaining UI (Next.js).
