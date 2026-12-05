# Master Specification (summary)

The authoritative document is `docs/AXIOM_Options_Analyst_V3_Master_Prompt.pdf`
(AXIOM V3). This file summarizes it and records the owner's governing principle.

## Governing principle (owner, 2026-12-05)

Quantitative analysis is the primary methodology. All approved trading
strategies must be based on measurable, reproducible, statistically validated
rules. Technical, fundamental, macroeconomic, sentiment, news and
alternative-data analysis are supporting inputs: their influence must be
quantifiable, independently tested and justified by demonstrated improvement
in out-of-sample performance. AI supports hypothesis generation, research,
interpretation and communication; it does not replace calculations,
statistical evidence or validated rules. The objective is a sustainable
quantitative edge in options swing trading over 2–8 week holds.

## Non-negotiables (spec §2)

- No real-money trades, no production order endpoints, no live-trading credentials.
- Never fabricate data, sources or results; never use future information.
- Never auto-approve strategies, bypass risk controls or validation, or delete failed experiments.
- Enforce in code and network policy, not only in prompts.

## Organization

Owner → CIO → four departments: Strategy Laboratory (Inventor, Backtester,
Skeptic, Refiner, Librarian), Market Intelligence (News Scout, Flow Scout,
Editor, Sentiment Gauge), Analyst Desk (Setup Scanner, Why Explainer), Risk &
Performance (Risk Manager, Regime Detector, Events Calendar, Weekly Review).
Skeptic and Risk Manager hold veto power nobody can override. Six shared
services: Orchestrator, Data Quality Controller, Benchmark Challenger, Paper
Execution Auditor, Financial Calculation Engine, Strategy Health Monitor.

## Validation pipeline (spec §18)

1. Register hypothesis, rules, data, criteria and parameter ranges before testing.
2. Development on 2018–2022; count every variant.
3. Walk-forward with purge/embargo.
4. Independent out-of-sample on 2023+.
5. Protected final holdout, one use per family.
6. Robustness: parameter, cost, regime, ticker sensitivity.
7. Paper probation: 8–12 weeks, target ≥30 trades.
8. Owner approval with full evidence.
9. Continuous monitoring; suspend/retire by rule.

## Risk limits (spec §11, provisional)

0.5–1% normal risk per idea, 2% absolute cap, 5% aggregate open risk, 2% per
ticker, 3% per correlated sector, undefined-risk selling prohibited. These are
implemented in `options_analyst/risk.py` (`RiskLimits`).
