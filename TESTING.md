# Testing

```bash
python -m pytest -q
```

97 tests, all passing at the Phase 2 build. Test data is SYNTHETIC unless stated.

| File | Covers |
|---|---|
| `tests/test_pricing.py` | Known answers (Hull Example 15.6: call 4.76, put 0.81), put-call parity with dividends, Greeks vs finite differences, IV round trip and impossible-price rejection, American early-exercise premium, payoff/max loss/max profit/breakevens for long call/put and all four verticals, unlimited-risk detection, multi-expiry refusal, expired legs valued at intrinsic, multiplier scaling, HV, expected move, sizing, drawdown |
| `tests/test_safety.py` | GET-only, host/path allowlist, order/account paths blocked, production host refused, redirect to order endpoint blocked and audited, repository scan for order code, Tradier adapter parsing via mocked transport |
| `tests/test_risk_paper.py` | Risk caps (per idea, aggregate, ticker, sector), naked-short prohibition, DTE/liquidity, configurable limits; paper fills at bid/ask + slippage + fees, independent portfolios, veto records nothing, missing quotes cannot fill, expiry settlement; quality checks (crossed, stale, future timestamp, expired, wide spread, bad IV, bad OHLC, duplicates); events; regime; ingestion; fixture determinism |
| `tests/test_lab.py` | Point-in-time modeled quotes, backtest no-look-ahead (future prices shocked, results unchanged), simulator unbiased on random walks, costs reduce results, no midpoint fills, DSR penalizes trials, PBO on noise vs skill, bootstrap, registry: renamed-failure refusal, roles/state machine, synthetic promotion block, one-time owner-only holdout, approval needs probation + owner; lab pipeline never promotes synthetic; recorder immutability; live leg construction; probation refuses synthetic; scanner |
| `tests/test_yahoo_history.py` | Yahoo provider with fake yfinance, missing IV stays missing, FRED/OHLC parsers, raw history cache |
| `tests/test_api.py` | End-to-end API: status, calculator, expired-leg refusal, risk cap validation, paper open + veto, market views, audit trail |

Not yet covered: corporate actions, physical assignment, live provider
verification (Yahoo/FRED/Tradier run offline with fakes), backtests on recorded chains.
