# Testing

```bash
python -m pytest -q
```

69 tests, all passing at the Phase 1 build. Test data is SYNTHETIC unless stated.

| File | Covers |
|---|---|
| `tests/test_pricing.py` | Known answers (Hull Example 15.6: call 4.76, put 0.81), put-call parity with dividends, Greeks vs finite differences, IV round trip and impossible-price rejection, American early-exercise premium, payoff/max loss/max profit/breakevens for long call/put and all four verticals, unlimited-risk detection, multi-expiry refusal, expired legs valued at intrinsic, multiplier scaling, HV, expected move, sizing, drawdown |
| `tests/test_safety.py` | GET-only, host/path allowlist, order/account paths blocked, production host refused, redirect to order endpoint blocked and audited, repository scan for order code, Tradier adapter parsing via mocked transport |
| `tests/test_risk_paper.py` | Risk caps (per idea, aggregate, ticker, sector), naked-short prohibition, DTE/liquidity, configurable limits; paper fills at bid/ask + slippage + fees, independent portfolios, veto records nothing, missing quotes cannot fill, expiry settlement; quality checks (crossed, stale, future timestamp, expired, wide spread, bad IV, bad OHLC, duplicates); events; regime; ingestion; fixture determinism |
| `tests/test_api.py` | End-to-end API: status, calculator, expired-leg refusal, risk cap validation, paper open + veto, market views, audit trail |

Not yet covered (later phases): corporate actions, physical assignment,
look-ahead in backtests, holdout permissions, versioning, reproducibility of experiments.
