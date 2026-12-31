# CommerceHub review notes

The initial review on 31 December 2026 used source commit `0f2861d`. All 49 existing tests passed, but additional exploratory probes uncovered defects. The follow-up reliability revision (`9844625b4f5797232f7a434f0c0cf32cf545ab72`) was independently tested with the original 49 plus 15 new regressions: **64 passed, no failures, errors or skips**. The subsequent address-display security revision [`d274cc2`](https://github.com/Taruni1104/CommerceHub/commit/d274cc231afcdc06307d404530dd0385f680d3e1) passed **65/65 tests** (23.884 s, isolated PostgreSQL), adding one regression for safe HTML rendering.

## Fixed and independently reverified

| Original finding | Change | Follow-up verification |
| --- | --- | --- |
| Paid final unit became available after expiry | Success consumes reserved units and writes movement once; expiry excludes consumed reservations. | REG-01: repeated success and future expiry leave all counters zero; one movement. |
| Unsigned anonymous simulated callback processed | External mock callback uses required signature with configured HMAC secret; unset disables it. | REG-04: unsigned 403 and valid HMAC 200. |
| Checkout of new customer's missing cart returned 500 | Create/lock the cart and return a controlled validation error for empty checkout. | REG-06: 400 and zero orders. |
| Parallel coupon usage could exceed limit | Shared coupon row lock protects validation and order creation. | REG-09: two real PostgreSQL threads, one success and one limit rejection. |
| Cart remained populated after creation | Clear items and coupon after atomic order creation. Same-key retry returns existing order. | REG-05: cart empty, one order. |
| Conflicting payment replay risk | Lock order and payment; reject incompatible outcomes and event ID reuse. | REG-02: conflicting callbacks rejected; succeeded state preserved. |
| Expiry helper not scheduled, could allow late payment | Command expires pending orders and marks payment failed; local Compose worker defined every 60 seconds. | REG-03: explicit expiry and late-success rejection verified. Actual worker schedule remains untested. |
| Static app health despite unavailable database | Database SELECT readiness check. | REG-08: HTTP 200 with DB and 503 with simulated cursor exception. |
| Customer address line inserted into innerHTML without escaping (static review) | Escape API-sourced address data at the HTML rendering boundary. | REG-16: API retains literal text; template calls escapeHtml. A Node check of the actual render function confirmed escaped markup in the mock sink. Browser E2E remains unverified. |

## Other verified improvements

- Admin customer management is scoped to Customer records, allows activation/deactivation, and prevents role elevation; customer access denied. Admin coupon API validates percentage fields and supports deactivation (REG-10, REG-11).
- Password reset email contains workable UID/token (in-memory email backend only); login with browser-context CSRF enforcement rejects missing tokens (REG-12, REG-13).
- A 100-character checkout key yields a fixed 64-character reservation key (REG-14).
- Paid customer cancellation returns a controlled error; authorized admin full simulated refund is separate from physical returns/restocking (REG-07).
- Local HTTP tests verified customer/admin UI, health, schema, Swagger, catalogue and anonymous admin denial (REG-15). Three template JavaScript syntax checks passed; 163 static files collected. Docker was not independently rerun, and this evidence is not an end-to-end browser session.

## Remaining deployment and product work

| Area | Remaining verification |
| --- | --- |
| Public hosting | A dedicated public HTTPS deployment with persistent PostgreSQL/media, migrations, readiness, private evaluator credentials and backup checks is not yet verified. |
| Expiry schedule | Management command and Compose worker exist; actually running the worker or hosting cron and checking expiry timings remain necessary. |
| Email | SMTP settings are configurable, but real email delivery and private reset links need staging verification. |
| Gateway | Mock HMAC authentication is not a real payment provider integration; real provider signature validation, retries and reconciliation would be required. Refunds are full only; physical returns/restock is separate. |
| UI | New admin/customer/coupon and cart controls exist, but complete browser workflows and media uploads need manual QA. |
| Performance | Query-count regression uses a small catalogue fixture. Benchmark larger datasets under realistic traffic and check query plans. |
| Scope | Two OpenAPI enum naming warnings remain. The full concurrency scenario through simultaneous checkout HTTP requests and admin adjustment in parallel is still marked not run. |

The [QA workbook](CommerceHub_Test_Cases.xlsx) captures the earlier failures in Regression History and the current automated/targeted retest results. No production data or private credentials were used. The [data flow](DATA-FLOW.md) describes the current tested implementation, not a hypothetical finished deployment.

## Assumptions

Session-based Django authentication is used instead of JWT; tax/shipping are zero. Payment simulation is not a real monetary transaction. A personal 5–8 minute walkthrough demonstrating the architecture, lock strategy and trade-offs remains part of the assignment handoff.
