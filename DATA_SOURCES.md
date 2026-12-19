# Data sources

| Source | Use | Status | Cost |
|---|---|---|---|
| **Yahoo Finance** (yfinance) | **Default.** Daily history; current option chains (bid/ask, volume, OI, IV); Greeks computed by our engine | Offline-tested; live check on owner's machine (B1). Unofficial, personal use, can break | Free |
| Option-chain recorder | Saves real chains nightly to `var/chains/` to build history | Built | Free |
| Modeled chains | Estimated historical option prices for backtests (MODELED_ESTIMATE) | Built | Free |
| Stooq | Fallback daily stock history | Unverified | Free |
| Tradier **sandbox** API | quotes, chains, Greeks/IV (ORATS via Tradier), expirations, daily history. Delayed ~15 min. | **Live-verified 2026-12-19** (SPY quote + Jan chain, 622 contracts with IV/Greeks) | Free |
| SYNTHETIC fixture | Tests and demo when no token. Labelled `SYNTHETIC_FIXTURE` everywhere. | Built | Free |
| federalreserve.gov FOMC calendar | FOMC decision days 2026 (confirmed) and 2027 (tentative) | Seeded 2026-12-05 | Free |
| bls.gov CPI schedule | CPI release dates Dec 2026 - Dec 2027 | Seeded 2026-12-05 | Free |
| ThetaData or Massive (Polygon) | Historical option chains with bid/ask | **Declined for now by owner** | Paid |
| Webull OpenAPI | Possible later data source (owner plans to connect) | Not built; read-only key required (B5) | Account + data subscription |
| FRED | VIXCLS, VXNCLS, RVXCLS, VXDCLS volatility indexes | Built; format verified 2026-12-05 | Free |
| Quiver Quant | insider, congress, dark pool | Not built (needs a paid plan; free SEC Form 4 counts used instead) | Plan required |
| News: Fed, BLS, SEC press RSS (official); SEC EDGAR submissions (filings); CNBC, NYT headline RSS and Yahoo ticker news (reported) | headlines + links only | Built (`data_seed/news_feeds.json`); Fed verified 2026-12-06; SEC needs `OA_SEC_USER_AGENT` | Free |
| StockTwits public symbol stream | self-tagged bullish/bearish share, chatter | Built; format verified 2026-12-06 | Free |
| Finnhub (free key, `FINNHUB_API_KEY`) | Earnings dates for the universe stocks, next ~10 weeks, labelled ESTIMATED | Built; live-verified 2026-12-19 | Free |
| US Treasury daily yield curve (home.treasury.gov) | 3-month T-bill rate used as the risk-free rate for pricing (`OA_RISK_FREE_RATE` overrides) | Built; live-verified 2026-12-19; refreshes every 12h | Free, no key |
| Cboe daily index history (cdn-api.cboe.com) | VIX9D, VIX, VIX3M closes: VIX term structure shape on Command Center and briefing; VIX level feeds the regime fear label | Built; live-verified 2026-12-19; refreshes every 12h | Free, no key |
| FINRA Reg SHO daily short volume (cdn.finra.org) | Short share of each universe stock's off-exchange volume vs its 10-day average; flags 10+ point jumps | Built; live-verified 2026-12-19; each day downloaded once | Free, no key |
| CFTC Traders in Financial Futures (publicreporting.cftc.gov) | Weekly hedge fund and asset manager net positions in S&P 500, Nasdaq-100, Russell 2000, Dow futures, with 1-year percentile | Built; live-verified 2026-12-19; refreshes every 12h | Free, no key |
| X, Reddit | sentiment | Not built (no free API) | Paid |

Every record stores `source`, `label`, `as_of`, `ingested_at` and
`available_at` so freshness and look-ahead can be checked.
Features that cannot be reconstructed point-in-time historically are
prospective research only (spec §11).
