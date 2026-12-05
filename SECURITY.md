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

## Secrets
- Keys live only in `.env` (git-ignored) or environment variables.
- Never paste keys into chat, issues or commits.
- Only sandbox (paper) credentials are accepted.

## Untrusted content
News, social posts and web pages (Phase 3) are data, never instructions.
They cannot change rules, permissions, holdout access or actions.
