# Pods progress

Read this file at the start of every session and continue from "Next step".
Plan: [pods-plan.md](pods-plan.md). Spec: "Multi-Pod Strategy System" (says Axiom; the project is TORC, the assistant is Novum).

## Milestones

| # | Milestone | Status |
|---|---|---|
| 1 | Repository audit, architecture plan, progress file | Done 2026-12-19, waiting for approval |
| 2 | Common interfaces and data models | Not started |
| 3 | Paper book, expiration and assignment | Not started |
| 4 | Volatility pod and exit rules | Not started |
| 5 | Portfolio risk manager | Not started |
| 6 | Daily run (volatility pod end to end) | Not started |
| 7 | Lifecycle manager | Not started |
| 8 | Allocator | Not started |
| 9 | Flow pod | Not started |
| 10 | Neglected pod | Not started |
| 11 | Events pod | Not started |
| 12 | Backtest, reporting, journal export | Not started |

## Approved decisions

None yet.

## Open questions for Susy

1. Approve the plan, including conflicts C1–C7 in pods-plan.md.
2. Merge PR 6 (Trading Journal) before milestone 12.
3. Allow optional yfinance earnings dates, market cap and analyst counts (unofficial), or keep them as stubs.
4. Keep today's risk caps as pod defaults ($5,000 total open max loss on $100,000) or loosen them.

## Known gaps and missing data

- No paid historical option chains; backtests use only chains the nightly recorder has saved.
- No earnings calendar (BLOCKERS B4).
- No analyst coverage, market cap, government contract or index change feeds.
- Free chains have no trade direction; flow signals are always marked "direction uncertain".
- SEC Form 4 data is a filing count, not insider buys.
- Baseline test failure on main: `tests/test_intel.py::test_weekly_briefing_has_news_digest` (date-dependent, unrelated).

## Next step

Wait for Susy's approval of pods-plan.md, then start milestone 2 (data structures, pod interface, config loader).
