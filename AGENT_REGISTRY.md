# Agent registry

Agents are logical roles, not separate AI models (spec §27). Deterministic
roles are plain tested code.

| # | Role | Department | Phase | Status | Implementation |
|---|---|---|---|---|---|
| 00 | CIO | - | 2 | planned | |
| 01 | Inventor | Strategy Lab | 2 | planned | |
| 02 | Backtester | Strategy Lab | 2 | planned | |
| 03 | Skeptic (veto) | Strategy Lab | 2 | planned | |
| 04 | Refiner | Strategy Lab | 2 | planned | |
| 05 | Librarian | Strategy Lab | 2 | planned | |
| 06 | News Scout | Market Intelligence | 3 | planned | |
| 07 | Flow Scout | Market Intelligence | 3 | planned | |
| 08 | Editor | Market Intelligence | 3 | planned | |
| 09 | Setup Scanner | Analyst Desk | 2 | stub: reports NO QUALIFYING SETUPS | `api.py /api/status` |
| 10 | Sentiment Gauge | Market Intelligence | 3 | planned | |
| 11 | Risk Manager (veto) | Risk & Performance | 1 | **built** | `risk.py` |
| 12 | Regime Detector | Risk & Performance | 1 (basic) | **built (rule-based, unvalidated)** | `regime.py` |
| 13 | Events Calendar | Risk & Performance | 1 | **built (FOMC, CPI)** | `events.py` |
| 14 | Why Explainer | Analyst Desk | 3 | planned | |
| 15 | Weekly Review | Risk & Performance | 4 | planned | |
| A | Central Orchestrator | Infrastructure | 2 | planned | |
| B | Data Quality Controller | Infrastructure | 1 | **built** | `data/quality.py` |
| C | Benchmark Challenger | Infrastructure | 2 | planned | |
| D | Paper Execution Auditor | Infrastructure | 2 | partial: fill model | `paper.py FillModel` |
| E | Financial Calculation Engine | Infrastructure | 1 | **built** | `engine/` |
| F | Strategy Health Monitor | Infrastructure | 4 | planned | |
