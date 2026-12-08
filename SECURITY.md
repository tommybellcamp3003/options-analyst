# Security and paper-only enforcement

Real-money execution is blocked at several independent layers:

1. **No order code.** The repository contains no function that sends orders.
   `tests/test_safety.py::test_no_order_placement_code_in_repository` fails the
   build if POST/PUT/DELETE calls or order paths appear in the package.
2. **Network guard** (`options_analyst/safety.py`). Every outbound request
   goes through `SafeClient`, which allows only HTTPS GET to
   `sandbox.tradier.com/v1/markets/*`. Account, order, position, user and
   OAuth paths are blocked even on allowed hosts, redirects are re-checked,
   and blocked attempts are written to the audit log.
3. **Production refusal.** Configuring `api.tradier.com` (the live brokerage)
   or a token that looks like a live token raises an error at startup.
4. **Risk Manager veto** on every paper position; undefined-risk selling is
   prohibited.
5. **Append-only records.** Paper transactions, snapshots and the audit log
   have no update/delete code paths.

6. **Owner-only decisions.** Opening the protected holdout and approving or
   rejecting strategies require the owner role (typed confirmation in the
   local dashboard, or `--i-am-the-owner` on the CLI). The dashboard has no
   login because it runs only on your own computer; do not expose port 8000
   to the internet.
7. **Yahoo Finance exception.** `yfinance` makes its own read-only requests to
   Yahoo (a data-only service with no trading). All other providers go
   through `SafeClient`.

## Secrets
- Keys live only in `.env` (git-ignored) or environment variables.
- Never paste keys into chat, issues or commits.
- Only sandbox (paper) credentials are accepted.

## Untrusted content
News, social posts and web pages (Phase 3) are data, never instructions.
They cannot change rules, permissions, holdout access or actions.

## Phase 3 news and social sources
- New hosts are allowlisted by exact host and path prefix (GET only): federalreserve.gov `/feeds/`, bls.gov `/feed/`, sec.gov (two paths), data.sec.gov `/submissions/`, api.stocktwits.com symbol streams, and the CNBC/NYT RSS paths (WSJ removed 2026-12-08: feed frozen since Jan 2025).
- Feeds are parsed with `defusedxml` (entity-expansion and external-entity attacks refused).
- Headlines and social posts are data. Social message bodies are never shown in briefings; headline text is escaped in the dashboard and links open only if they are `https://`.
- No article bodies are scraped and no paywall is bypassed.
- The SEC contact string comes from `.env` (`OA_SEC_USER_AGENT`), never from code.
