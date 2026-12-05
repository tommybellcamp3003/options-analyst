# Research protocol

Applies from Phase 2. Written now so the infrastructure is built to support it.

1. **Register before testing**: family, hypothesis, economic/behavioural
   rationale, prediction target, universe, entry/exit, holding period (2-8
   weeks), contract selection, risk controls, permitted regimes, allowed
   parameter ranges, evaluation criteria, benchmark.
2. **Data splits**: development 2018-2022; independent out-of-sample 2023+;
   a protected final holdout that the Refiner can never access and that is
   consumed once per family.
3. **Count every variant** tested, for multiple-testing corrections
   (Deflated Sharpe Ratio, Probability of Backtest Overfitting).
4. **Realistic simulation**: historical chains, bid/ask fills (never assume
   midpoint), fees, slippage, liquidity, early exercise/assignment, expiry.
5. **Two layers** (spec §13): first test whether the signal predicts the
   underlying (direction, magnitude, volatility); then test the options
   structure chosen to express it. Diagnose failures by layer.
6. **Supporting inputs** (news, sentiment, flow, AI features) enter only as
   quantified features and must improve out-of-sample results versus the same
   strategy without them.
7. **Paper probation**: 8-12 weeks and at least 30 trades where feasible.
8. **Owner approval** with full evidence. Nothing is auto-approved.
9. **Ledger**: every hypothesis, failure and rejection is preserved;
   renamed failures are not new discoveries.
