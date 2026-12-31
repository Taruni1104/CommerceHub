# CommerceHub API Documentation

Interactive Swagger: `/api/docs/`. OpenAPI schema: `/api/schema/`.

## Authentication

- `POST /api/auth/register/`
- `POST /api/auth/login/`
- `POST /api/auth/logout/`
- `GET/PATCH /api/auth/profile/`
- `POST /api/auth/password/change/`
- `POST /api/auth/password/reset/`
- `POST /api/auth/password/reset/confirm/`
- `GET/POST/PATCH/DELETE /api/auth/addresses/`

## Catalog

- `GET /api/products/` search/category/min_price/max_price/order/pagination.
- `GET /api/products/{id}/`
- Admin `POST/PATCH/DELETE /api/products/`
- `GET /api/categories/`
- Admin `POST/PATCH/DELETE /api/categories/`
- Admin `POST/PATCH/DELETE /api/product-images/`

## Cart/checkout/orders

- `GET /api/cart/`
- `POST/PATCH/DELETE /api/cart/items/`
- `POST/DELETE /api/cart/coupon/`
- `POST /api/checkout/`
- `GET /api/orders/`, `/api/orders/{id}/`
- `POST /api/orders/{id}/cancel/`
- Admin `POST /api/orders/{id}/status/`

## Payment/inventory/dashboard/reports

- `POST /api/payments/initiate/`, `/simulate/`, `/webhook/`
- `GET /api/payments/`, `/api/payments/{id}/`
- Admin `POST /api/payments/{id}/refund/`
- Admin inventory list/adjust/reserve/release/movement.
- Admin `GET /api/admin/customers/` and `PATCH /api/admin/customers/{id}/` to activate/deactivate customer accounts.
- Admin `GET/POST /api/admin/coupons/` and `PATCH /api/admin/coupons/{id}/` for coupon management.
- `GET /health/` verifies database readiness (200 or 503).
- Admin dashboard/reports.

## Error format

DRF validation errors return field-keyed JSON. Business errors return `{"detail": "..."} `. HTTP codes include 400, 401, 403, 404, 409.

## Simulated external webhook

The optional mock callback is disabled when SIMULATED_WEBHOOK_SECRET is unset. With one configured, send the SHA-256 HMAC over the exact raw JSON body in the X-CommerceHub-Signature header. Unsigned requests return 403. This mock signature does not represent a real gateway integration. The authenticated simulation endpoint works on the customer’s own eligible order.
