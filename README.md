# CommerceHub

CommerceHub is a small e-commerce management platform built with Django and Django REST Framework. I wanted the backend to do more than simply create and display records: the difficult parts are keeping stock consistent, making sure a customer cannot read another customer's data, and handling the same checkout or payment event more than once.

The customer interface supports the catalogue, cart, checkout and simulated payment flow. The administrative interface provides catalogue and stock operations, order information and database-backed reporting. This is a working backend prototype rather than a production payment service.

## Technology

| Layer | Choice |
| --- | --- |
| Application | Python 3.11+, Django 5.2, Django REST Framework |
| Data | PostgreSQL 16 |
| Frontend | Django templates and JavaScript consuming the REST API |
| Authentication | Django sessions and CSRF protection |
| API reference | drf-spectacular (OpenAPI / Swagger) |
| Runtime | Docker Compose, Gunicorn, Nginx |

## Start here

- [Architecture and modules](docs/ARCHITECTURE.md) — how requests move through the application.
- [Database design and ER diagram](docs/DATABASE-DESIGN.md) — model relationships and constraints.
- [Data flow and order lifecycle](docs/DATA-FLOW.md) — checkout, inventory, payment and admin workflows.
- [QA test case workbook (.xlsx)](docs/CommerceHub_Test_Cases.xlsx) — 49 automated cases and 18 separate exploratory / gap cases with priorities, steps, expected outcome, observed result and evidence. Download the workbook to filter and review it.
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

Compose includes PostgreSQL, one-shot migration and collectstatic services, Gunicorn, and Nginx. Named database, static and media volumes persist across normal container restarts. Secure session/CSRF cookies require HTTPS in production; use the direct debug setup for local HTTP authentication checks, or configure local HTTPS rather than weakening production cookies.

### Local URLs

| Page | Direct development server | Docker proxy |
| --- | --- | --- |
| Customer | http://127.0.0.1:8000/ | http://127.0.0.1:8080/ |
| Admin dashboard | http://127.0.0.1:8000/admin-ui/ | http://127.0.0.1:8080/admin-ui/ |
| Django admin | http://127.0.0.1:8000/admin/ | http://127.0.0.1:8080/admin/ |
| Swagger | http://127.0.0.1:8000/api/docs/ | http://127.0.0.1:8080/api/docs/ |
| API prefix | /api/ | /api/ |
| App liveness | /health/ | /health/ |

Use an authenticated session and CSRF token for protected write requests. For example, in Swagger or a session-aware API client, send this JSON to `POST /api/checkout/` using an existing cart and your own address IDs:

```json
{
  "idempotency_key": "demo-checkout-001",
  "billing_address": 1,
  "shipping_address": 1
}
```

The checkout service retrieves prices and validates availability itself. The client does not supply an authoritative total. A repeat of the same key by the same customer returns the existing order; keys owned by another customer are rejected.

## Data integrity and security decisions

- **Stock:** available = on-hand minus reserved. Reservation and adjustments lock inventory rows with `select_for_update()` in PostgreSQL transactions. Releasing an already released reservation is safe; a separate consumption step is still missing for settled orders.
- **Orders:** product name, SKU, price and address snapshots retain the order's historical values. State transitions are explicitly checked so an ordinary customer cannot cancel a dispatched order.
- **Payments:** the gateway is simulated, with unique transaction/event identifiers and idempotent replay handling. It is deliberately not a real payment integration.
- **Permissions:** Django sessions and DRF permissions protect administrative operations; customer queries are scoped to the authenticated user's own records. Secrets remain environment variables.
- **Performance:** catalogue selectors and pagination constrain repeated queries; the current query-count test is a small fixture, not a production load benchmark.

## Testing

See [the QA workbook](docs/CommerceHub_Test_Cases.xlsx) and [test evidence](docs/TESTING.md) for the individual cases and what remains untested.

Independent rerun against source commit `0f2861d` on 31 December 2026: **49 passed, 0 failed, 0 skipped** (Python 3.12.16, PostgreSQL 16.2, isolated Django test database). The test database was created, migrated and destroyed. This verifies the existing automated assertions, not every assignment requirement. Separate local probes found three defects (sold stock becomes available after expiry, anonymous unsigned simulated webhook accepted, and checkout without a cart returns HTTP 500). Two local HTTP smoke cases passed. See the workbook for evidence.

Use environment variables pointing at your disposable PostgreSQL instance, then run:

```powershell
$env:DJANGO_DEBUG="true"
$env:POSTGRES_CONN_MAX_AGE="0"
python manage.py test -v 2 --noinput
```

## Deployment and remaining work

The Docker configuration is included; no public deployment URL or hosting-provider credentials are verified. Before submission, a public HTTPS deployment and private evaluator credentials are needed. The reviewed source has several important limitations:

- A successful payment updates payment/order status but does not consume reserved stock. The reservation expiry service exists but is not wired to a scheduler; this needs a safe consumption and expiry lifecycle.
- Coupon usage counts are checked but not serialized across concurrent customers. The checkout path also leaves cart items in place. A new customer submitting checkout before a cart exists receives HTTP 500 instead of a controlled validation error.
- The simulated webhook accepts unsigned requests. Do not expose it as a real payment webhook on the public internet without proper authorization and provider signature verification.
- The health endpoint reports app liveness only; database readiness needs a separate check.
- Browser UI coverage is partial, as are admin management workflows. Full browser and production HTTPS checks are still required.
- Large-catalogue performance and query-plan measurements remain pending.

Tax and shipping are assumed zero. I chose a modular monolith rather than separate services to keep transaction boundaries clear. For a larger system, I would strengthen the payment/inventory lifecycle, add a worker for expiry/retries, and measure query performance before introducing caches or splitting services.

Read the [audit notes](docs/PROJECT-AUDIT.md) and [deployment notes](docs/DEPLOYMENT.md) before treating the implementation as production-ready. The simulated payment pathway must not be used for real financial transactions.
