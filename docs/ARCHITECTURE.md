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

Checkout and payment callback processing use `transaction.atomic()`. Inventory reservation/release/adjustment lock inventory/reservation rows. Checkout locks cart row. Payment callback locks payment row. Refund locks/reloads payment.

## Frontend

Django Templates customer/admin pages use JavaScript `fetch()` to consume actual REST APIs. The UI is intentionally minimal; backend correctness remains the priority.

## Architecture diagram

![CommerceHub architecture](diagrams/architecture.svg)

The browser templates and REST API run in the same Django application. In Compose, Nginx routes application requests to Gunicorn and serves static/media volumes. One-shot initialization services run migrations and collectstatic separately from web workers. The current /health/ endpoint confirms application liveness, not database readiness. See [the checkout data flow](DATA-FLOW.md) for the transaction sequence.
