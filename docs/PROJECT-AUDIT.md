# CommerceHub review notes

Reviewed source: `0f2861dfdb3137ba947d8e3ff305be3319bb93b4` on 31 December 2026.

## What is working in the isolated tests

- The Django/DRF backend has modular authentication, catalogue, inventory, cart, orders, payments, dashboard and reporting APIs.
- All 49 existing test methods passed in an independent Python 3.12.16 / PostgreSQL 16.2 rerun. The database was isolated and destroyed afterward. The final-unit reservation test used real PostgreSQL connections and concurrent threads.
- Local HTTP smoke checks reached the customer and admin templates, Swagger/OpenAPI, product listing and liveness. Anonymous dashboard requests were forbidden. These are not browser interaction tests.
- Dockerfile, Compose with PostgreSQL, Gunicorn, Nginx and one-shot migration/static collection are present. Docker was not independently rerun in this review.

## Findings to address before public evaluation

| Priority | Finding and evidence | Next step |
| --- | --- | --- |
| Critical | Executed: after successful simulated payment and later explicit expiry, sold last unit became available again (on-hand 1, reserved 0). | Complete atomic stock consumption and ensure expiry skips settled reservations; add payment/expiry regression tests. |
| Critical | Executed: unsigned anonymous simulated callback returned HTTP 200 and processed event. | Restrict simulation and implement authenticated/signed callback path before public use. |
| High | Executed: authenticated checkout without a Cart row returned HTTP 500 (Cart.DoesNotExist). | Validate empty/missing cart and return controlled 4xx. |
| High | Static review: coupon usage counts are not serialized as part of a shared coupon lock; parallel customers may exceed a usage cap. | Lock/check usage atomically and test parallel final coupon use. |
| High | Static review: expiry helper is not wired to a scheduler; cart remains populated after checkout. | Add controlled expiry processing and decide/test cart lifecycle. |
| Medium | Static review: app /health/ always reports OK; DB check is only separate Compose service health. | Add database-aware readiness and test the unavailable case. |
| High | Public deployment and HTTPS not verified; UI flows and administrative management are partial. | Complete required UI flows and deploy safely with temporary evaluator credentials shared privately. |
| Medium | Query-count test is a small catalogue fixture. | Measure thousands of rows, query plans and response timings in isolated environment. |

The [test workbook](CommerceHub_Test_Cases.xlsx) separates the verified suite, executed local probes and planned cases. The [data flow](DATA-FLOW.md) reflects the implementation as it is, not how it should behave after fixes.

## Assumptions and trade-offs

Session authentication is allowed for the same-origin template frontend; JWT is not implemented. Tax/shipping are zero. Payments are simulated only, with no actual gateway credentials. The app has no verified production media storage, backups or public hosting. Do not claim deployment or public readiness until these are checked. A 5–8 minute personal walkthrough is still needed for submission; the candidate should demonstrate their understanding of transactions, security boundaries, and the gap remediation plan.
