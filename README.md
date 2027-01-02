# CommerceHub

CommerceHub is a small e-commerce management platform built with Django and Django REST Framework. I wanted the backend to do more than simply create and display records: the difficult parts are keeping stock consistent, making sure a customer cannot read another customer's data, and handling the same checkout or payment event more than once.

The customer interface supports the catalogue, cart, checkout and Razorpay test-mode or explicitly enabled mock payment flow. The administrative interface provides catalogue and stock operations, order information and database-backed reporting. The provider integration rejects live-mode keys; this is an assignment/test system, not a real-money payment service.

## Live evaluation

- [Customer storefront](https://unique-caring-production-b41076c4.up.railway.app/)
- [Admin sign in](https://unique-caring-production-b41076c4.up.railway.app/admin-ui/)
- [API reference](https://unique-caring-production-b41076c4.up.railway.app/api/docs/)
- [Database health](https://unique-caring-production-b41076c4.up.railway.app/health/)

Use the evaluator credentials provided privately; do not publish passwords or authenticator keys. The hosted application uses PostgreSQL and Razorpay TEST mode only.

## Technology

| Layer | Choice |
| --- | --- |
| Application | Python 3.11+, Django 5.2, Django REST Framework |
| Data | PostgreSQL 16 |
| Frontend | Django templates and JavaScript consuming the REST API |
| Authentication | Django sessions and CSRF protection |
| API reference | drf-spectacular (OpenAPI / Swagger) |
| Runtime | Docker Compose, Gunicorn, Nginx, WhiteNoise |

## Start here

- [Architecture and modules](docs/ARCHITECTURE.md) — how requests move through the application.
- [Database design and ER diagram](docs/DATABASE-DESIGN.md) — model relationships and constraints.
- [Data flow and order lifecycle](docs/DATA-FLOW.md) — checkout, inventory, payment and admin workflows.
- [QA test case workbook (.xlsx)](docs/CommerceHub_Test_Cases.xlsx) — 65 historical automated cases, 18 exploratory cases and a regression history sheet with priorities, steps, expected outcome, observed result and evidence. Download the workbook to filter and review it.
- [API reference](docs/API-DOCUMENTATION.md) · [Test instructions and evidence](docs/TESTING.md) · [Deployment](docs/DEPLOYMENT.md)
- [Security decisions](docs/SECURITY.md) · [Performance notes](docs/PERFORMANCE.md) · [Technical decisions](docs/TECHNICAL-DECISIONS.md) · [Known gaps and review](docs/PROJECT-AUDIT.md)

## Architecture at a glance

![CommerceHub application architecture](docs/diagrams/architecture.svg)

The views and serializers are the HTTP boundary; service functions keep checkout, stock reservations and payment operations in one place. Read selectors handle catalogue, dashboard and report queries. PostgreSQL is important here because its transactions, constraints and row-level locks are central to stock correctness.

## Run locally

### Option 1 — Python/Django (Windows PowerShell)

Use an isolated PostgreSQL database and an activated virtual environment. The settings module reads process environment variables; copying .env.example alone does **not** load them for a direct Python process.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

$env:DJANGO_DEBUG="true"
$env:POSTGRES_HOST="127.0.0.1"
$env:POSTGRES_PORT="5432"
$env:POSTGRES_DB="commercehub"
$env:POSTGRES_USER="commercehub"
$env:POSTGRES_PASSWORD="<local-database-password>"

python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Change the host, credentials and database to your local development instance. Do not use a production database for tests. Debug mode and Django's development server are for local development only.

### Option 2 — Docker Compose

```powershell
Copy-Item .env.example .env
# Replace placeholder secrets and database password in .env before starting.
docker compose up --build -d
docker compose ps
curl.exe http://127.0.0.1:8080/health/
docker compose down
```

Compose includes PostgreSQL, one-shot migration and collectstatic services, Gunicorn, a reservation-expiry worker and Nginx. Named database, static and media volumes persist across normal container restarts. Secure session/CSRF cookies require HTTPS in production; use the direct debug setup for local HTTP authentication checks, or configure local HTTPS rather than weakening production cookies.

### Local URLs

| Page | Direct development server | Docker proxy |
| --- | --- | --- |
| Customer | http://127.0.0.1:8000/ | http://127.0.0.1:8080/ |
| Admin dashboard | http://127.0.0.1:8000/admin-ui/ | http://127.0.0.1:8080/admin-ui/ |
| Django admin | http://127.0.0.1:8000/admin/ | http://127.0.0.1:8080/admin/ |
| Swagger | http://127.0.0.1:8000/api/docs/ | http://127.0.0.1:8080/api/docs/ |
| API prefix | /api/ | /api/ |
| Application + DB readiness | /health/ | /health/ |

Use an authenticated session and CSRF token for protected write requests. For example, in Swagger or a session-aware API client, send this JSON to `POST /api/checkout/` using an existing cart and your own address IDs:

```json
{
  "idempotency_key": "demo-checkout-001",
  "billing_address": 1,
  "shipping_address": 1
}
```

The checkout service retrieves prices and validates availability itself. The client does not supply an authoritative total. The checkout transaction clears purchased cart items; retries with the same customer/key return the existing order, while keys owned by another customer are rejected. If payment fails or expires, create a new cart and checkout.

## Data integrity and security decisions

- **Stock:** available = on-hand minus reserved. Reservation and adjustments lock inventory rows with `select_for_update()` in PostgreSQL transactions. Successful payment consumes stock exactly once, while failure, cancellation, or expiry releases eligible reservations. Coupon rows are locked to serialize the final usage check.
- **Orders:** product name, SKU, price and address snapshots retain the order's historical values. State transitions are explicitly checked so ordinary customer cancellation cannot bypass paid-order refund handling or dispatch restrictions.
- **Payments:** Razorpay TEST MODE uses server-created INR orders, HMAC verification against the stored order ID, and a provider fetch confirming the exact captured amount, currency and order. Stock is consumed atomically once. Mock mode requires explicit configuration; separate webhook secrets protect both paths. No real-money keys or charges are supported.
- **Permissions:** Django sessions and DRF permissions protect administrative operations; customer queries are scoped to the authenticated user's own records. Customer-address display now encodes API text before injecting it into the HTML. Secrets remain environment variables.
- **Performance:** catalogue selectors and pagination constrain repeated queries; the current query-count test is a small fixture, not a production load benchmark.

## Role-based access

Identity comes from the authenticated Django session and stored user role, not a role selector on the login page. Navigation reflects the server-assigned role; API permission classes and ownership checks enforce the same boundaries even when someone calls the API directly.

| Capability | Customer | Admin | Super Admin |
| --- | --- | --- | --- |
| Browse public catalogue | Yes | Public catalogue (management workspace) | Public catalogue (management workspace) |
| Own cart, addresses, checkout, payment initiation/verification | Yes | No | No |
| Read and cancel own order, view own payment history | Own records | Fulfillment access only | Fulfillment access only |
| Catalogue, inventory, orders, customer accounts, coupons, reports and payment administration | No | Yes | Yes |
| Create, list, enable/disable ordinary Admin accounts | No | No | Yes |
| Manage own authentication and optional two-step verification | Yes | Yes | Yes |

Administration uses /admin-ui/. The native Django maintenance console /admin/ is reserved for staff-enabled Super Admin accounts. The normal sign-in redirects administrator sessions to their control room, not the shopping flow. Only ordinary Admin accounts can be created through the Super Admin interface; privilege escalation to Super Admin is not exposed in a public form.

### Two-step verification

From Account security (administrator workspace or customer account), confirm your password, add the private time-based setup key to an authenticator app and enter the current code. Save the one-time recovery codes privately; they are displayed only at activation. Future sign-ins require the password and a fresh authenticator code or unused recovery code. Replaying a previously accepted authenticator step is refused. Enrolled users cannot skip the challenge through the API, native administrator form or an old session. Enrollment is opt-in for the evaluation environment so existing evaluator accounts are not unexpectedly locked out. Lost authenticator access is handled with stored recovery codes; no plaintext secret sharing or mail-based bypass. No email-based OTP is claimed.

## Testing

See [the QA workbook](docs/CommerceHub_Test_Cases.xlsx) (historical baseline) and [test evidence](docs/TESTING.md) for individual cases and what remains untested. On 2 January 2027 the complete integrated suite passed **92/92 tests, zero failures/errors/skips** in 105.650 seconds on a disposable PostgreSQL database; migration consistency and Django system checks passed. Actual Chromium browser tests also exercised customer accounts, inline cart controls, checkout and mock payment, order detail, responsive layout, and two-step verification. See the latest QA evidence for the precise scope.

Historical independent rerun against [source revision `d274cc2`](https://github.com/Taruni1104/CommerceHub/commit/d274cc231afcdc06307d404530dd0385f680d3e1) on 31 December 2026: **65 passed, 0 failed, 0 skipped** (Python 3.12.16, Django 5.2.10, PostgreSQL 16.2, isolated test database; 23.884 s). The test database was created, migrated and destroyed. The suite includes the original 49 and 16 regression methods, including the customer-address HTML escaping fix. A Node check of the actual rendering function confirmed that markup in an address becomes literal text. At that historical revision Chromium was unavailable; the subsequent January browser retest succeeded. Three earlier failures (sold stock becoming available after expiry, unsigned mock callback, cartless checkout returning 500) are now fixed and verified. The QA workbook preserves their original observations and current retest evidence. Local HTTP smoke, 163 collected static files and three template JavaScript syntax checks also passed; Docker and production deployment were not rerun.

Use environment variables pointing at your disposable PostgreSQL instance, then run:

```powershell
$env:DJANGO_DEBUG="true"
$env:POSTGRES_CONN_MAX_AGE="0"
python manage.py test -v 2 --noinput
```

## Deployment and remaining work

The Docker configuration is included and the application is hosted on Railway at the public HTTPS links above. The prior January deployment and browser smoke checks verified catalogue, account, cart, checkout, mock test payment and admin workflows. Remaining operational limits:

- The expiry management command is included, and Compose defines a worker. A deployed worker/schedule still needs operational verification.
- The mock webhook uses HMAC-SHA256 and denies requests without a configured secret. Razorpay TEST MODE verification uses the stored order, captured payment and exact total; optional provider webhooks require a separate secret. Gateway captures after reservation expiry require manual reconciliation; provider refunds are not simulated locally. Physical returns/restocking are a distinct, unimplemented flow.
- Password reset link construction and delivery were verified with Django’s in-memory backend; Railway Trial/Hobby blocks outbound SMTP, so live email delivery is not claimed. The optional HTTPS Resend backend requires a verified sender/API key and actual receipt testing. Authenticator-based two-step verification does not depend on email.
- Admin customer/coupon APIs and corresponding UI controls exist. Full production media persistence and large-scale operational checks remain separate from local browser and API testing.
- The public HTTPS site is available; two nonfatal OpenAPI enum naming warnings remain.
- Large-catalogue performance and query-plan measurements remain pending.

Tax and shipping are assumed zero. I chose a modular monolith rather than separate services to keep transaction boundaries clear. For a larger system, I would strengthen the payment/inventory lifecycle, add a worker for expiry/retries, and measure query performance before introducing caches or splitting services.

Read the [current review and regression history](docs/PROJECT-AUDIT.md) and [deployment notes](docs/DEPLOYMENT.md) before treating the implementation as production-ready. The application is restricted to test-mode payment flows; neither payment pathway may be used for real financial transactions.


### Integration setup (January 2027)

[Railway and test gateway deployment configuration](docs/DEPLOYMENT.md) includes the exact PostgreSQL service reference, persistent media path, Razorpay test variables and alternative HTTPS transactional email backend. A verified sender/provider key is required for email; no real charge or hosted email delivery is claimed. The integration suite passed **74/74 tests** on isolated PostgreSQL 16.2 (provider HTTP mocked); see [QA evidence](docs/TESTING.md).

### Checkout and invoice update

The complete follow-up suite passed **105/105 tests (zero errors, failures or skips; 133.202 seconds)** on fresh isolated PostgreSQL. Actual Chromium also verified the full customer checkout, address lookup/duplicate rejection, pending order recovery, real PDF download and browser history/logout behavior with zero JavaScript page errors. See [the latest QA evidence](docs/TESTING.md).

The customer can search the offline India Post postal directory using locality, district or PIN and choose a matching post office; a city/district may have many PINs. The snapshot is from May 2024 (public republished India Post data), not a live delivery validation. The city/district and other fields remain editable, and manual entry is always available. [Dataset provenance and license](accounts/data/README.md). Addresses equivalent after case, whitespace and postal/country normalization are rejected for the same account; historical duplicate rows remain intact and are deduplicated in new checkout choices.

The shopping bag disables checkout when empty, asks for saved billing/shipping addresses, and uses **Place order** before payment. An existing eligible pending order can still be paid from order history after the cart clears. Customer navigation uses browser history and clears private page state after logout.

Confirmed successful test payments create an immutable downloadable PDF receipt plus one durable email outbox entry, not a GST tax invoice. Customers can download their own invoice from Order detail. Email is queued by default; [invoice email configuration and worker instructions](docs/INVOICES.md) explain the required verified provider, sender and periodic worker. Railway Trial SMTP egress is unavailable, so receipt download works independently of email and actual inbox delivery is not claimed. A stable provider message ID and explicit retry controls avoid duplicate notifications as far as the transport permits. Existing paid orders can be backfilled for invoice download without emailing historical orders.

### Signed transactional email delivery

The optional CommerceHub-specific HTTPS mail relay supports password-reset links and future paid test-mode receipts on hosts with blocked SMTP egress. It is not a generic mail endpoint: Ed25519 signatures, a durable one-time database claim, bounded message schemas and a verified sender protect the flow. The existing service can run a future-only outbox worker with an explicit cutoff; ambiguous delivery holds for manual reconciliation instead of automatically resending. See [relay and invoice configuration](docs/INVOICES.md) and [the separate Vercel relay source](mail_relay/README.md). Never put keys, tokens or SMTP credentials into the repository. Actual hosted inbox receipt must be verified separately.
