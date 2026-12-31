# CommerceHub Security Decisions and Audit

## Authentication

- Secure Django session authentication is used.
- Passwords are hashed by Django's configured password hashers.
- Django password validators enforce similarity, length, common-password, and numeric-password checks.
- Registration always assigns the Customer role.
- Login/logout use Django session handling.
- Password reset requests return a non-disclosing response.

## Authorization

- Admin/super-admin permission classes protect administrative mutations.
- Customer address querysets are filtered to `request.user`.
- Customer order querysets are filtered to `request.user`.
- Payment querysets are filtered by `order__user` for customers.
- Cart querysets are user-owned.
- Object-level ownership checks are used for customer addresses/orders.
- Frontend restrictions are not relied upon.

## CSRF and cookies

- Django CSRF middleware remains enabled.
- Session authentication uses CSRF protection.
- Session cookie is HTTP-only.
- Session/CSRF cookies are secure when `DJANGO_DEBUG=false`.
- `X_FRAME_OPTIONS=DENY`.
- `SECURE_PROXY_SSL_HEADER` is configured for HTTPS reverse proxies.

## Input and data safety

- DRF serializers validate request fields.
- Decimal prices, quantities, and constraints are validated.
- ORM querysets prevent raw SQL injection.
- Django templates autoescape untrusted content.
- Error responses avoid database exception traces.
- Production `SECRET_KEY` must be configured; the settings reject the development placeholder when debug is false.

## Secrets and environment

- `.env` is ignored.
- `.env.example` contains placeholders only.
- Database credentials and secret key come from environment variables.
- No real payment credentials are used.
- Simulated payment is explicitly not a real financial transaction.

## Payment webhook limitation

- The current simulated webhook endpoint is AllowAny for development/demo.
- A real Razorpay/Stripe integration must verify signatures and webhook secrets.
- Real webhook handlers must use idempotent event identifiers, retries, and transactional processing.
- The current simulated endpoint must not be described as real gateway integration.

## Remaining audit items

- Explicit `@extend_schema` serializer annotations for custom APIViews.
- CORS policy is not configured because the initial frontend is same-origin.
- Production HTTPS/Nginx/Docker settings are not yet configured.
- Public deployment security verification is blocked until a verified cloud deployment exists.
- Product image upload validation now enforces 5 MB, JPEG/PNG/WebP, and Pillow verification. Explicit malware scanning/virus scanning is not implemented.
- Simulated payment webhook is AllowAny; real gateway signature verification/retry handling is not implemented.
- Sensitive server-side exception traces are logged by Django/Gunicorn in production; log retention/redaction policy is not configured.
