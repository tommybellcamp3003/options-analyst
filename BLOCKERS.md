# Blockers and open questions for the owner

| # | Item | Needed for | Status |
|---|---|---|---|
| B1 | **Tradier sandbox token** (free) to replace synthetic data with real delayed data. Put it in `.env`, never in chat or git. | Phase 1 live-data verification | Waiting on owner |
| B2 | **Historical options data provider** for 2018-present chains with bid/ask (ThetaData vs Massive/Polygon). Both cost money; nothing will be bought without approval. | Phase 2 backtests | Decision needed |
| B3 | **Scorecard thresholds**: minimum return, max drawdown, win rate, profit factor, paper duration. | Phase 2 approval gate | Owner to set |
| B4 | **Earnings dates source** (Tradier corporate calendar or other). Until then tickers show "earnings UNKNOWN". | Events calendar | Open |
| B5 | **VIX / term structure data** for the regime detector (FRED is free). | Regime | Open |
| B6 | **Quiver Quant API plan** for insider/congress/dark-pool data. | Phase 3 Flow Scout | Open |
| B7 | Owner sign-off on Phase 1 acceptance before Phase 2 starts (spec §31). | Phase 2 | Waiting on owner |

## Live-integration verification status

- Tradier sandbox adapter: written against Tradier's documented response
  format and tested with mocked responses. **Not yet verified against the live
  sandbox** (no token yet). Do not treat as verified until B1 is done.
