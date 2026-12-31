# CommerceHub Technical Decisions and Interview Notes

## Why service layer?

Checkout, inventory, payment callback, refund, cancellation, and coupon calculation require transactions and multiple model operations. Services keep HTTP views thin and make operations testable.

## Why row locks?

`select_for_update()` on inventory row serializes concurrent reservations/adjustments. Python-level checks alone cannot prevent overselling. Database constraints provide final safety. A shared coupon row lock also serializes the final coupon use across different carts. A real two-thread PostgreSQL test covers this.

## Why immutable snapshots?

Order items store product name/SKU/unit price/discount/final total. Product price changes/deactivation cannot rewrite historical orders.

## Why idempotency keys?

Checkout idempotency key and unique order key prevent duplicate orders. Payment event identifier prevents repeat effects and conflicting callback status is rejected. Successful stock consumption happens exactly once. Refund reference prevents duplicate refunds (full simulated refunds only; physical restock is separate).

## Why session auth?

Initial frontend is same-origin Django Templates. Secure session auth plus CSRF is simpler and appropriate. JWT could be added for mobile/SPA clients.

## Trade-off

The initial design uses a monolithic modular Django project with PostgreSQL. It is simpler to deploy/test and explain. At significantly higher scale, split payment/order/inventory services, add Redis queues/cache, read replicas, and asynchronous workers. This increases operational complexity.

## Interview topics

- Python mutable defaults: avoid mutable defaults; use `None`.
- Generators: lazy iteration; use for large sequences.
- Decorators: `transaction.atomic` wraps function and transaction.
- Exceptions: expected business errors use explicit classes.
- Context managers: `transaction.atomic()` rollback/commit.
- GIL: threads share process; PostgreSQL concurrency is external.
- Django middleware: request/response pipeline.
- Serializer: validation/representation.
- Permission: endpoint/object authorization.
- Signals: avoid for critical transaction logic; explicit services are clearer.
- `transaction.atomic`: rollback on exception.
- PostgreSQL isolation/locking: row locks serialize inventory.
- Query plans: use `EXPLAIN ANALYZE` on report queries.
