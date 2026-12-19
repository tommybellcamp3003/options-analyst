# Blockers and open questions for the owner

| # | Item | Needed for | Status |
|---|---|---|---|
| B1 | **First live run on your computer** to verify Yahoo Finance and FRED downloads (the build environment blocks those sites, so they are tested offline only). | Real data | Waiting on owner |
| B2 | Paid historical options data (ThetaData / Massive). | Exact backtests | **Declined for now** (owner, 2026-12-05). Using modeled prices + nightly recorder + paper probation instead. |
| B3 | **Scorecard thresholds** in `data_seed/scorecard.json` (min profit factor, max drawdown, probation length...). Current values are provisional. | Approval gate | Owner to review |
| B4 | Earnings dates source (free). | Events | **Resolved 2026-12-19**: Finnhub free key. Without the key, tickers still show "earnings UNKNOWN". |
| B5 | **Webull API** (owner plans to connect). Webull keys belong to a real brokerage account; the spec forbids storing live-trading credentials. Use market-data/read-only permissions only; adapter will be allowlisted to market-data endpoints. | Optional data source | Owner to obtain key; decision if only trade-capable keys exist |
| B6 | Schedule the daily routine: now one command, `scripts\schedule_daily_windows.ps1` (README "Daily routine"). | Free history, probation | Owner (run the script once) |
| B7 | Owner sign-off on Phase 2 before Phase 3 (spec §31). | Phase 3 | Owner said "start phase 3" (2026-12-06) |
| B8 | SEC EDGAR needs a contact in the User-Agent. Set `OA_SEC_USER_AGENT` in `.env` to enable filings and the SEC press feed. | Company filings | Owner (optional) |
| B9 | Schedule daily `news` + `briefing`: covered by the `daily` command in B6. | Phase 3 research | Owner (same script) |
| B10 | Owner sign-off on Phase 3 before Phase 4. | Phase 4 | Waiting on owner |

## Live-integration verification status

- Yahoo Finance adapter: offline tests with a fake yfinance; **not yet verified live**.
- FRED CSV: format verified by fetching VIXCLS on 2026-12-05; downloader tested offline.
- Stooq fallback: not verified (may require a key); used only if Yahoo fails.
- Tradier sandbox adapter: mocked tests only; no token.
- Fed press RSS and StockTwits JSON formats: verified 2026-12-06 by fetching public pages; collectors tested offline.
- CNBC RSS verified live 2026-12-08. WSJ RSS (feeds.a.dj.com) found frozen at 27 Jan 2025 and removed.
- BLS, SEC, NYT RSS and Yahoo `Ticker.news`: parsers accept standard RSS/Atom and both yfinance news shapes; **not yet verified live** (blocked in the build environment).
