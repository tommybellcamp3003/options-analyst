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
