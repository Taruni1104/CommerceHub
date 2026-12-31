# CommerceHub Architecture

## Request flow

HTTP → URLconf → DRF authentication/permission → serializer validation → view → service/selector → ORM transaction → PostgreSQL → serializer response.

## Applications

- `accounts`: custom user, role, profile, address, auth.
- `catalog`: category/product/image.
- `inventory`: inventory/movement/reservation and concurrency services.
- `cart`: cart/item and server calculation.
- `coupons`: coupon rules and discount.
- `orders`: checkout/order/snapshot/status.
- `payments`: simulated payment/event/refund.
- `dashboard`: database metrics/recent records.
- `reports`: aggregation/report selectors.
- `common`: shared exceptions/permissions.

## Service-layer responsibility

Checkout, inventory reservation/release/adjustment, payment callback processing, refund, cancellation, and coupon calculation use service functions. Views remain HTTP adapters. Models enforce constraints. Selectors optimize reads.

## Transaction boundaries

Checkout and payment callback processing use `transaction.atomic()`. Inventory reservation/release/adjustment lock inventory/reservation rows. Checkout locks cart, coupon and products in deterministic order, then reserves inventory. Payment processing locks order and payment before consuming/releasing reservations. Refund locks order/payment. The worker expires reservations and moves pending orders to payment failed.

## Frontend

Django Templates customer/admin pages use JavaScript `fetch()` to consume actual REST APIs. The UI is intentionally minimal; backend correctness remains the priority.

## Architecture diagram

![CommerceHub architecture](diagrams/architecture.svg)

The browser templates and REST API run in the same Django application. In Compose, Nginx routes application requests to Gunicorn and serves static/media volumes. One-shot initialization services run migrations and collectstatic separately from web workers. WhiteNoise also serves collected static files when using a standalone Gunicorn app container. The /health/ endpoint now performs a database readiness query; the regression test confirms 200 when available and 503 on a simulated database failure. A separate expiry command runs periodically in the Compose reservation-expiry service; its deployed schedule is pending verification. See [the checkout data flow](DATA-FLOW.md) for the transaction sequence.
