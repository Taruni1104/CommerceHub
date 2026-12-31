# CommerceHub Security Decisions and Audit

## Authentication

- Secure Django session authentication is used.
- Passwords are hashed by Django's configured password hashers.
- Django password validators enforce similarity, length, common-password, and numeric-password checks.
- Registration always assigns the Customer role.
- Login/logout use Django session handling. A browser-context login without a CSRF token is rejected (regression tested).
- Password reset requests return a non-disclosing response; an in-memory email link and token were successfully used in a regression test. Production SMTP remains unverified.

## Authorization

- Admin/super-admin permission classes protect administrative mutations.
- Customer address querysets are filtered to `request.user`.
- Customer order querysets are filtered to `request.user`.
- Payment querysets are filtered by `order__user` for customers.
- Cart querysets are user-owned.
- Object-level ownership checks are used for customer addresses/orders.
- Frontend restrictions are not relied upon. New admin-only customer management exposes customer activation status, not role elevation; admin-only coupon management validates discounts.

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
- Django templates autoescape untrusted content. JavaScript must encode API text separately before building HTML. The customer address-rendering path now escapes address IDs, street lines and cities; a REST/template regression and an independent Node mock-sink check verified the address-line fix. Full browser validation remains outstanding.
- Error responses avoid database exception traces.
- Production `SECRET_KEY` must be configured; the settings reject development, build, example and empty placeholders when debug is false.

## Secrets and environment

- `.env` is ignored.
- `.env.example` contains placeholders only.
- Database credentials and secret key come from environment variables.
- No real payment credentials are used.
- Simulated payment is explicitly not a real financial transaction.

## Payment webhook limitation

- The simulated endpoint is reachable externally only with a configured SIMULATED_WEBHOOK_SECRET and valid X-CommerceHub-Signature HMAC-SHA256 over raw request bytes. The unsigned test returns 403; the valid signed test returns 200. It is not a real provider webhook.
- A real Razorpay/Stripe integration must verify signatures and webhook secrets.
- Real webhook handlers must use idempotent event identifiers, retries, and transactional processing.
- The current simulated endpoint must not be described as real gateway integration.

## Remaining audit items

- Explicit `@extend_schema` serializer annotations for custom APIViews.
- CORS policy is not configured because the initial frontend is same-origin.
- Production runtime configuration exists; actual deployment HTTPS, cookies, host/CSRF origin configuration and proxy behavior are not independently verified.
- Public deployment security verification is blocked until a verified cloud deployment exists.
- Product image upload validation now enforces 5 MB, JPEG/PNG/WebP, and Pillow verification. Explicit malware scanning/virus scanning is not implemented.
- Simulated payment HMAC and replay behavior are tested; real payment provider integration remains unimplemented.
- Sensitive server-side exception traces are logged by Django/Gunicorn in production; log retention/redaction policy is not configured.
