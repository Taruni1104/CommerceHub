# CommerceHub Technical Assumptions

1. The initial project started from an empty workspace; this document records design assumptions, while the current implemented system is documented in the README and audit.
2. Python 3.11+ is the minimum supported runtime.
3. Django Templates will be the initial frontend because it avoids unnecessary framework complexity and can consume the REST API.
4. PostgreSQL is mandatory for development, tests, concurrency, and production.
5. SQLite is not an acceptable substitute for concurrency verification.
6. JWT or secure session authentication may be used; secure session authentication will be preferred initially for simpler CSRF/cookie handling.
7. Customer ordinary cancellation applies only to eligible unpaid orders. Paid orders require admin refund; physical restock is separate. Shipped/delivered orders cannot be cancelled by ordinary customers.
8. Taxes and shipping are assumed to be zero for the initial implementation unless explicitly configured later.
9. Payment integration is simulated only. External mock callbacks require configured HMAC signing; no real gateway credentials or real financial transaction claims will be made.
10. Stock reservation is separate from on-hand stock. Available stock equals on-hand minus reserved.
11. Checkout idempotency will use a client-provided key with a database unique constraint.
12. Order items will store immutable product name, SKU, unit price, quantity, discount, and final total snapshots.
13. Public deployment URLs and evaluator credentials cannot be created or claimed without verified cloud access.
14. The initial implementation will prioritize correctness, transactions, authorization, tests, and documentation over visual polish.
