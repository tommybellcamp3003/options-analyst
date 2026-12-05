# Options Analyst (AXIOM V3)

A quantitative research system for **options swing trades held 2–8 weeks**.
It is an **analyst only**: it never places real orders. Trading happens only
in backtests and paper (pretend-money) portfolios.

The governing rule: **numbers first**. Every approved strategy must be a
measurable, reproducible rule that has passed statistical validation on data
it has never seen. News, sentiment and AI commentary are supporting inputs and
must prove they improve out-of-sample results before they influence anything.
The system is allowed to conclude that no reliable edge exists.

The full specification is in [`docs/AXIOM_Options_Analyst_V3_Master_Prompt.pdf`](docs/AXIOM_Options_Analyst_V3_Master_Prompt.pdf),
summarized in [`MASTER_SPECIFICATION.md`](MASTER_SPECIFICATION.md).

## Status: Phase 1 (Foundation) built, awaiting owner sign-off

| Phase | What | Status |
|---|---|---|
| 1 Foundation | calculation engine, options calculator, paper-only safety, data providers + quality checks, Risk Manager, paper accounting, events, basic regime, minimal dashboard | **Built, 69 tests passing** |
| 2 Strategy Lab | Inventor, Backtester, Skeptic, Refiner, Librarian, registry, walk-forward, holdout, scorecard, Setup Scanner | Not started (needs your OK + a historical data choice) |
| 3 Intelligence | News/Flow scouts, Editor briefing, Sentiment, Why Explainer | Not started |
| 4 Advanced | health monitor, weekly review, portfolio research, agent control | Not started |

See [`ROADMAP.md`](ROADMAP.md) and [`BLOCKERS.md`](BLOCKERS.md).

## Run it (5 minutes)

You need Python 3.11+.

```bash
git clone https://github.com/tommybellcamp3003/options-analyst
cd options-analyst
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m pytest -q                                   # all tests should pass
uvicorn options_analyst.api:app --reload
```

Open http://127.0.0.1:8000.

Without a data key it runs on **SYNTHETIC test data**, and a yellow banner says
so on every page. To use real (15-minute delayed) market data, get a free
Tradier **sandbox** token (https://developer.tradier.com/user/sign_up), then:

```bash
cp .env.example .env      # then paste your token into .env
```

`.env` is git-ignored; never commit keys.

## What you can do in Phase 1

- **Options Calculator**: build long calls/puts and the four vertical spreads,
  see cost, max profit, max loss, breakevens, Greeks, the payoff chart, and
  modelled P/L at 2, 4 and 8 weeks with IV ±5 points. The Risk Manager
  approves or vetoes it and sizes it to your risk budget.
- **Watchlist**: the 12-ticker research universe with price, 1d/5d change,
  20-day realized volatility, trend, and events inside an 8-week window.
- **Command Center**: market regime (rule-based, not yet validated), upcoming
  FOMC and CPI dates (from the Fed and BLS websites), safety status.
- **Paper Portfolios**: three separate pretend-money accounts (Laboratory,
  Probation, Approved). Fills use the real bid/ask plus slippage and fees.
- **Trade Ideas** honestly shows **NO QUALIFYING SETUPS** until a strategy
  survives the Phase 2 validation pipeline and you approve it.
- **Audit**: an append-only log of every paper action, veto and blocked request.

## Glossary for beginners

- **Call / put**: the right to buy / sell 100 shares at the strike price before expiry.
- **Debit spread**: buy one option and sell a cheaper one; you pay up front and your loss is capped.
- **Credit spread**: sell one option and buy a further-out one; you receive cash up front and your loss is capped.
- **Breakeven**: the stock price at expiry where the trade neither makes nor loses money.
- **IV (implied volatility)**: how much movement the option price is "expecting"; high IV makes options expensive.
- **Greeks**: delta (sensitivity to stock price), theta (daily time decay), vega (sensitivity to IV), gamma (how fast delta changes).
- **Out-of-sample**: data a strategy was not built on. Passing on it is the main defence against fooling ourselves.
