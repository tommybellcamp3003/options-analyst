# Agent registry

Agents are logical roles, not separate AI models (spec §27). Deterministic
roles are plain tested code.

| # | Role | Department | Phase | Status | Implementation |
|---|---|---|---|---|---|
| 00 | CIO | - | 2 | **built (pipeline orchestration)** | `lab/pipeline.py Lab.run_all` |
| 01 | Inventor | Strategy Lab | 2 | **built (curated library)** | `lab/strategies.py inventor_library` |
| 02 | Backtester | Strategy Lab | 2 | **built (modeled chains)** | `lab/backtest.py` |
| 03 | Skeptic (veto) | Strategy Lab | 2 | **built** | `lab/skeptic.py` |
| 04 | Refiner | Strategy Lab | 2 | **built (bounded, dev data only)** | `Lab._refinements` |
| 05 | Librarian | Strategy Lab | 2 | **built** | `lab/registry.py` |
| 06 | News Scout | Market Intelligence | 3 | **built** | `intel/news.py` |
| 07 | Flow Scout | Market Intelligence | 3 | **built** | `intel/flow.py` |
| 08 | Editor | Market Intelligence | 3 | **built** (deterministic briefing) | `intel/briefing.py` |
| 09 | Setup Scanner | Analyst Desk | 2 | **built** | `lab/live.py LiveDesk.scan` |
| 10 | Sentiment Gauge | Market Intelligence | 3 | **built** (descriptive) | `intel/sentiment.py` |
| 11 | Risk Manager (veto) | Risk & Performance | 1 | **built** | `risk.py` |
| 12 | Regime Detector | Risk & Performance | 1 (basic) | **built (rule-based, unvalidated)** | `regime.py` |
| 13 | Events Calendar | Risk & Performance | 1 | **built (FOMC, CPI)** | `events.py` |
| 14 | Why Explainer | Analyst Desk | 2/3 | **built** (deterministic; no LLM writes numbers) | `lab/live.py explain`, `intel/briefing.py Editor.explain` |
| 15 | Weekly Review | Risk & Performance | 4 | planned | |
| A | Central Orchestrator | Infrastructure | 2 | partial (CLI + lab thread) | `cli.py` |
| B | Data Quality Controller | Infrastructure | 1 | **built** | `data/quality.py` |
| C | Benchmark Challenger | Infrastructure | 2 | partial (random-entry benchmark) | `Lab._random_benchmark` |
| D | Paper Execution Auditor | Infrastructure | 2 | partial: fill model + probation runs | `paper.py`, `lab/live.py` |
| E | Financial Calculation Engine | Infrastructure | 1 | **built** | `engine/` |
| F | Strategy Health Monitor | Infrastructure | 4 | planned | |
