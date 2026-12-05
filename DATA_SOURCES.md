# Data sources

| Source | Use | Status | Cost |
|---|---|---|---|
| Tradier **sandbox** API | quotes, chains, Greeks/IV (ORATS via Tradier), expirations, daily history. Delayed ~15 min. | Adapter built, mocked tests pass; **live verification pending token** | Free |
| SYNTHETIC fixture | Tests and demo when no token. Labelled `SYNTHETIC_FIXTURE` everywhere. | Built | Free |
| federalreserve.gov FOMC calendar | FOMC decision days 2026 (confirmed) and 2027 (tentative) | Seeded 2026-12-05 | Free |
| bls.gov CPI schedule | CPI release dates Dec 2026 - Dec 2027 | Seeded 2026-12-05 | Free |
| ThetaData or Massive (Polygon) | Historical option chains with bid/ask for backtests | **Not chosen; requires owner approval to purchase** | Paid |
| FRED / ALFRED | VIX, rates, macro with vintages | Planned | Free |
| Quiver Quant | insider, congress, dark pool | Planned (Phase 3) | Plan required |
| News (Reuters, CNBC, WSJ, NYT, Bloomberg, Fed, SEC) | headlines / filings | Planned (Phase 3); public or licensed only, no paywall bypass | Varies |
| X, Reddit, StockTwits | sentiment | Planned (Phase 3) | Varies |

Every record stores `source`, `label`, `as_of`, `ingested_at` and
`available_at` so freshness and look-ahead can be checked.
Features that cannot be reconstructed point-in-time historically are
prospective research only (spec §11).
