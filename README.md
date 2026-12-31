# CommerceHub

Production-oriented Django/DRF e-commerce management platform.

## Overview

CommerceHub demonstrates Python, Django REST Framework, PostgreSQL, transactions, concurrency, authorization, inventory integrity, checkout idempotency, simulated payments, dashboard reporting, Docker, and Nginx.

## Stack

- Python 3.11+
- Django 5.2
- Django REST Framework
- PostgreSQL 16
- Session authentication + CSRF
- drf-spectacular/OpenAPI
- Django Templates frontend
- Docker Compose
- Gunicorn
- Nginx

## Architecture

Modular apps: `accounts`, `catalog`, `inventory`, `cart`, `coupons`, `orders`, `payments`, `dashboard`, `reports`, `common`. Complex operations live in service modules; selectors optimize queries; serializers validate HTTP input; views handle HTTP; models enforce database constraints.

## Database

Normalized models include custom User/Role, profiles/addresses, categories/products/images, inventory/movements/reservations, carts/items, coupons/usages, orders/items/status history, payments/events/refunds. PostgreSQL constraints enforce unique SKU, non-negative prices/inventory, reserved<=on-hand, unique order number/idempotency key, unique payment/event/refund references.

## Local setup

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
copy .env.example .env
python manage.py migrate
python manage.py runserver
```

PostgreSQL is required. Set `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`.

## Docker

```powershell
copy .env.example .env
docker compose up --build -d
curl.exe http://127.0.0.1:8080/health/
docker compose ps
docker compose down
```

Compose services: PostgreSQL, one-shot migrate, one-shot collectstatic, Gunicorn web, Nginx. PostgreSQL/static/media volumes persist. Migrations are controlled by a one-shot service and not blindly run by every web worker.

## API

- `/api/auth/register/`, `/login/`, `/logout/`, `/profile/`, `/password/change/`, `/password/reset/`
- `/api/categories/`, `/api/products/`, `/api/product-images/`
- `/api/cart/`, `/api/cart/items/`, `/api/cart/coupon/`
- `/api/checkout/`, `/api/orders/`, `/api/orders/{id}/cancel/`, `/api/orders/{id}/status/`
- `/api/payments/initiate/`, `/simulate/`, `/webhook/`, `/payments/{id}/refund/`
- `/api/admin/inventory/`, `/adjust/`, `/reserve/`, `/inventory-movements/`
- `/api/admin/dashboard/`
- `/api/admin/reports/sales/`, `/monthly/`, `/products/`, `/categories/`, `/orders/`, `/customers/{id}/`, `/orders/csv/`
- `/api/schema/`, `/api/docs/`

## Testing

```powershell
docker run -d --rm --name pgtest -e POSTGRES_DB=commercehub -e POSTGRES_USER=commercehub -e POSTGRES_PASSWORD=commercehub -p 5434:5432 postgres:16
$env:POSTGRES_HOST="127.0.0.1"; $env:POSTGRES_PORT="5434"; $env:POSTGRES_DB="commercehub"; $env:POSTGRES_USER="commercehub"; $env:POSTGRES_PASSWORD="commercehub"
python manage.py test -v 2
```

Actual final PostgreSQL suite: 49 tests passed, 0 failed, 0 skipped.

## Inventory concurrency

Reservation uses `transaction.atomic()` and `select_for_update()` on the inventory row. Available stock is on-hand minus reserved. A final-unit concurrent purchase test uses two real threads and PostgreSQL; only one succeeds. Repeated release is idempotent. Administrative adjustment locks the same inventory row.

## Checkout/idempotency

Checkout locks the cart row, checks the global idempotency key, recalculates server prices, reserves stock, creates order/items/address snapshots/status history, and rolls back on failure. Duplicate checkout returns the existing order.

## Payments

The payment gateway is simulated. It is not a real financial transaction. Payment events use unique event identifiers and transactional processing. Repeated callbacks are processed once. Failure releases active reservations. Refunds use unique refund references and lock/reload payment state.

## Security

See [docs/SECURITY.md](docs/SECURITY.md). Session auth/CSRF, password hashing, role/object permissions, environment secrets, ORM input safety, secure cookies, and production placeholder rejection are configured.

## Deployment

Docker Compose local deployment is verified. Public deployment is blocked until verified cloud account/provider credentials exist. Do not invent URLs. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Known limitations

- JWT is not implemented; secure session auth is used.
- Frontend is a minimal responsive SPA and does not cover every required admin/customer flow.
- Real Razorpay/Stripe integration is not implemented.
- Public deployment URL/credentials are not available.
- OpenAPI custom APIViews use explicit generic schema declarations; key request/response serializers are annotated. Two enum naming warnings remain.
- Full production HTTPS/provider verification remains pending.
