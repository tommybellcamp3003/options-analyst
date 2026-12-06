# Architecture decisions and deviations

Deviations from the spec are listed here so nothing is reduced silently.

## D1. SQLite by default instead of PostgreSQL (Phase 1)
Spec §12/§27 name PostgreSQL. Phase 1 data volume is tiny and the owner is a
beginner, so SQLite needs zero setup. All persistence uses SQLAlchemy, so
setting `OA_DATABASE_URL=postgresql+psycopg://...` switches to PostgreSQL
with no code change. Revisit in Phase 2 when historical chains arrive
(PostgreSQL for records, Parquet + DuckDB for history, per spec).

## D2. No-build HTML dashboard instead of Next.js/React/Tailwind (Phase 1)
Spec §27 names Next.js. §25 says "build progressively, not ahead of verified
engines" and §31 asks only for a "minimal dashboard" in Phase 1. A single
static page served by FastAPI keeps setup to `pip install`. The chart is a
dependency-free SVG instead of Plotly so the page works offline and loads no
third-party code. Migrate to Next.js when Phase 2-4 pages make it worthwhile.

## D3. Setup Scanner moved to Phase 2
The earlier chat plan put the scanner in Phase 1; the final spec (§31) puts
it in Phase 2, because it may only match **approved** strategies and none can
exist before the Strategy Lab. The Trade Ideas page shows "NO QUALIFYING
SETUPS" as the spec requires.

## D4. Expiry settlement is simplified
Expired paper legs settle in cash at intrinsic value of the underlying's
close. Physical exercise/assignment into shares and early assignment are not
simulated yet; the Risk Manager warns about early-assignment risk on every
short leg. To be extended before multi-leg lifecycle validation (spec §14).

## D5. Pricing model
European Black-Scholes-Merton with continuous dividend yield for Greeks and
scenarios; Cox-Ross-Rubinstein binomial for American prices. Discrete
dividends are not yet modelled. All model outputs are labelled THEORETICAL.

## D6. Max loss excludes fees
"Contractual max loss" follows the spec's definition (premium/width based).
Fees are tracked separately in paper accounting.

## D7. Modeled option prices instead of paid historical chains (Phase 2)
Owner chose free data (2026-12-05). Backtests price options with
Black-Scholes using an IV estimate (FRED volatility index for SPY/QQQ/IWM/DIA,
otherwise max(HV20, HV60) x 1.10), a simple put skew, and a bid/ask model
(ETFs: 0.5% half-spread, min $0.01; stocks: 1.5%, min $0.025; $0.65/contract).
Consequences, enforced in code: results are labelled MODELED_ESTIMATE; a pass is
provisional; approval requires paper probation on real prices. A test confirms
the simulator has no positive bias on random walks with fair prices.

## D8. Yahoo Finance as default provider
Owner's choice (free, no signup). Unofficial and personal-use only. `yfinance`
handles Yahoo's cookie handshake itself, so its traffic does not pass through
`SafeClient`; Yahoo has no trading capability, and the no-order-code test still
guards the repository. Tradier sandbox remains available.

## D9. Provisional scorecard
`data_seed/scorecard.json` values were set by Claude as a conservative start
and are marked PROVISIONAL until the owner sets them (spec: owner sets the scorecard).
Scorecards are versioned; changing thresholds never re-approves past results.

## D10. Inventor is a curated hypothesis library for now
Five literature-backed hypotheses with pre-registered parameter grids.
AI-generated hypotheses come later and will be registered the same way.

## D11. Same-day signal vs entry timing
Backtests act on the close AFTER the signal day. Live probation reads the
signal from the last completed session and enters at current quotes.

## D12. Intelligence readings are descriptive only (Phase 3)
Sentiment, flow and news tone are archived point-in-time and shown on the
dashboard, but no strategy, scanner or risk rule reads them. They can only
gain influence by being written into a strategy hypothesis and passing the
Strategy Lab gates (governing principle: supporting inputs must prove
out-of-sample value).

## D13. No LLM in the briefing (Phase 3)
The spec allows an LLM Why Explainer. The briefing and explainer are instead
assembled by fixed rules from collected data, every line tagged FACT,
REPORTED or READING. This keeps numbers reproducible and avoids invented
causes. An LLM summary can be layered on later as clearly labelled commentary.

## D14. Transparent lexicon instead of a black-box sentiment model
Headline tone uses a small visible word list (Loughran-McDonald spirit) with
simple negation, so each score can be traced to its words. Social sentiment
uses only messages users tagged themselves; untagged messages are not guessed.
A score needs at least 3 samples; otherwise it is INSUFFICIENT DATA.

## D15. Flow without trade direction
Free chains give volume and open interest but not buyer/seller side, so
"unusual" means only volume >= 500 and > 1.5x open interest. The app states
that intent cannot be inferred.
