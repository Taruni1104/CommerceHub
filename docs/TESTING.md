# CommerceHub QA and test evidence

The [QA workbook](CommerceHub_Test_Cases.xlsx) contains **65 automated methods**, 18 separately tracked exploratory/gap scenarios, and a Regression History tab recording the original findings and later retests. Do not add exploratory passes to the automated count.

## Isolated test execution

| Run | Source revision | Results |
| --- | --- | --- |
| Initial review, 31 Dec 2026 | `0f2861dfdb3137ba947d8e3ff305be3319bb93b4` | 49 passed, 0 failed/skipped; 16.909 s. Three subsequent exploratory failures. |
| Follow-up reliability review, 31 Dec 2026 | `9844625b4f5797232f7a434f0c0cf32cf545ab72` | **64 passed**, 0 failures, errors or skips; 25.516 s, DB teardown verified. |
| Address display security retest, 31 Dec 2026 | [`d274cc231afcdc06307d404530dd0385f680d3e1`](https://github.com/Taruni1104/CommerceHub/commit/d274cc231afcdc06307d404530dd0385f680d3e1) | **65 passed**, 0 failures, errors or skips; 23.884 s, isolated DB teardown verified. |

All three runs used Python 3.12.16, Django 5.2.10 and PostgreSQL 16.2 in isolated test databases, with synthetic fixtures. The reliability follow-up added 15 methods; a subsequent address-display fix added a sixteenth method in `common/tests/test_reliability.py`. No migration changes were required; the test DB was created, migrated and destroyed. Local HTTP entry-point checks passed; 163 static files collected and all three template JavaScript syntax checks passed. Two nonfatal OpenAPI enum naming warnings remain. Docker was unavailable for the independent rerun and the full browser and hosted deployment are still unverified. Chromium was unavailable; its download returned HTTP 403.

## Reproduce in a clean environment

Install requirements into a virtual environment and start a disposable PostgreSQL instance. One possible local Docker-based test database setup (PowerShell):

```powershell
docker run -d --rm --name commercehub-test-db -e POSTGRES_DB=commercehub -e POSTGRES_USER=commercehub -e POSTGRES_PASSWORD=local-test-only -p 5434:5432 postgres:16
$env:DJANGO_DEBUG="true"
$env:POSTGRES_HOST="127.0.0.1"
$env:POSTGRES_PORT="5434"
$env:POSTGRES_DB="commercehub"
$env:POSTGRES_USER="commercehub"
$env:POSTGRES_PASSWORD="local-test-only"
$env:POSTGRES_CONN_MAX_AGE="0"
python manage.py test -v 2 --noinput
docker stop commercehub-test-db
```

The local test account must be able to create the test database. Never point this command at a production database. The credential shown is disposable synthetic example data, not a deployment secret.

## Regression evidence

The 15 added tests cover paid stock consumption and expiry, callback replay conflict, late success rejection, simulated HMAC signature validation, cart clearing and cartless validation, paid cancellation, database readiness, real concurrent coupon usage, admin customer and coupon management, reset-email token usability, login CSRF, long idempotency keys, and local HTTP entry-point and anonymous admin access. The original 49 tests, including real PostgreSQL two-thread final-unit reservation, all still passed. REG-16 verifies that customer address text is preserved in the REST API but escaped in the HTML template. An independent Node run of the actual rendering function produced escaped text in a mock HTML sink; this is not a browser E2E test.

The three initial exploratory failures are now fixed and verified, rather than still being marked failed:

| Original failed probe | Baseline evidence | Current follow-up |
| --- | --- | --- |
| Paid last unit | Confirmed order on_hand=1, reserved=1; expiry later made it available again. | REG-01: consumed status, on_hand=reserved=available=0; replay and expiry do not release sold stock. |
| Anonymous unsigned mock callback | HTTP 200 event processed with no signature. | REG-04: unsigned 403, valid HMAC 200. |
| Checkout with no existing cart | HTTP 500, Cart.DoesNotExist. | REG-06: HTTP 400, no order. |

See [audit notes](PROJECT-AUDIT.md) and the workbook for current pass/partial/not-run/blocked status. Browser workflows, actual worker timing, real SMTP, public HTTPS and deployed databases remain to be verified.

## Test payment, email and production media integration — 1 January 2027

A fresh isolated PostgreSQL 16.2 database suite passed **74/74 tests with zero failures, errors or skips** (24.964 seconds, Django 5.2.10, Python 3.12). The 65-case workbook above remains historical evidence. Nine additional tests in the repository cover:

- Razorpay exact server-calculated INR order, signature and provider capture checks, no exposed key secret, idempotent replay and stock consumption.
- Signature rejection, wrong amount/currency/order, authorized or uncaptured results, disabled mock route, cross-customer denial, and live-key refusal.
- Optional signed provider webhook and duplicate delivery; late captured payment recorded for manual review without consuming unavailable stock.
- HTTPS transactional reset email request and its private fragment link; provider failure returns generic response and does not leak a reset token or provider diagnostic.
- Validated, canonicalized image upload and correct production media content type, nosniff, inactive/unregistered image denial.

The Razorpay and HTTPS mail calls used **mocked HTTP provider responses**. This proves application-side validation and database behavior, not a real provider checkout, webhook delivery, email inbox receipt or Railway deployment. A separate real test-mode checkout and actual sender verification remain required before claiming hosted end-to-end success.

## Role boundaries, checkout UX and two-step verification — 2 January 2027

The exact integrated source passed **92/92 automated tests, 0 failures/errors/skips** in 105.650 seconds against newly initialized local PostgreSQL 16.2 and Django 5.2.10, Python 3.12. The test database was created, migrated and destroyed; Django system check and makemigrations --check --dry-run passed. The earlier 79-case suite included the dedicated admin sign-in and CSRF protections. This follow-up adds five role boundary cases, seven authenticator security cases, and one native admin MFA case. The earlier workbook is a historical QA baseline rather than an exhaustive list of current automated methods.

| Test scope | Evidence |
| --- | --- |
| Admin and Super Admin shopping denial | Direct GET/POST/PATCH/DELETE cart and address endpoints, checkout, customer payment initiation/simulation/verification and customer order cancellation denied; no cart/order/payment records created. |
| Customer role | Allowed own cart; admin catalogue mutations, admin reports, inventory, account/coupon management, fulfillment and refund denied. Existing ownership tests continue. |
| Operations roles | Admin and Super Admin can read permitted operational endpoints; only Super Admin creates/manages ordinary Admin accounts, cannot elevate or modify a Super Admin through that API. Native Django console requires Super Admin plus Django staff permission. |
| TOTP and recovery | RFC test vector, password-required enrollment, encrypted secret storage, one-time recovery codes, replay protection across sessions, account-wide attempt lock, challenge expiry, password-change invalidation, stale session invalidation and native/API challenge scope isolation. |
| Native login | Dedicated form requires CSRF and active stored role; enrolled administrator must complete the same MFA challenge before dashboard access. Logout removes access. |
| Customer experience | Actual Chromium: fresh blank credentials, password-eye control, generic login error with registration option, real database-backed inline quantity controls and role-based admin redirect, responsive 390px viewport. Saved address, checkout, mock payment, confirmed order and full underlying order reference verified. Customer MFA setup, enable, recovery display cleared, logout, password-only challenge denies profile, recovery login and repeated recovery denial passed. Both Customer and Admin disabled MFA through their visible screens using password plus an unused recovery code; native admin challenge required the second factor before dashboard access. Super Admin only administrator-management panel and endpoint verified; ordinary Admin was denied. No browser page JavaScript errors observed. |

Two-step verification is optional to enroll, mandatory for every subsequent login once enabled. Tests use a disposable PostgreSQL database and synthetic accounts. No production accounts were enrolled, no real payment was charged and no actual hosted email delivery is claimed. The deployment must run the additive MFA migration before serving the new application. Retain the current strong Django secret key, as the TOTP encryption and recovery digest keys are derived with separate domain-specific labels.

## Address lookup, checkout flow and invoice outbox — 2 January 2027

All **105/105 tests passed, zero failures/errors/skips** in 133.202 seconds on disposable PostgreSQL 16.2; the test database was created, migrated and destroyed. Django system checks passed. Thirteen new methods are the five address and eight invoice/outbox cases. Actual integrated Chromium validated six postal choices for 600001, real duplicate rejection with one saved address, empty bag gating, Place order, independent pending order resume after page reload, confirmed mock payment, downloaded application/pdf receipt with PDF magic bytes, honest queued email status, confirmed-order controls disabled, and Back/Forward plus logout guest gates. Zero page JavaScript errors.

New tests cover:
- Actual offline postal locality/PIN data lookup, bounded 15 results and permission checks. Chennai 600001 returns multiple post-office choices, not one invented city-wide PIN. The May 2024 India Post snapshot and exact provenance are documented in the [data notes](../accounts/data/README.md); no runtime third-party lookup or personal address transmission.
- Normalized duplicate address rejection within the same customer, actual concurrent PostgreSQL POST (one successful creation, one friendly duplicate error), cross-account ownership denial, and preservation of legacy duplicate rows with one choice per address.
- Successful verified payment creates one immutable invoice snapshot and one email outbox row in the same transaction; failed or reconciliation-only captures create none. Callback replay, concurrency and database rollback are covered.
- Customer-owned PDF access with actual selectable text, expected INR total, safely rendered literal markup and stable bytes; mail delivery retries, concurrent claim, mock HTTPS attachment and provider idempotency, optional backfill without historical emails.
- Customer checkout controls use real cart data and saved addresses, pending order resume is independent of an empty bag, payment disabled for confirmed/cancelled orders and Chrome history does not reveal protected data after logout. PDF retrieval works without mail; actual inbox delivery is not claimed until a verified provider is configured.

Tests are performed with synthetic accounts and data, locally on PostgreSQL. No real charge, externally sent mail or production data modification occurred.

## Signed HTTPS transactional mail relay — 2 January 2027

The integrated PostgreSQL suite passed **125/125 tests, zero failures/errors/skips** in 134.781 seconds. An additional newly added complete signed-payment-receipt chain test passed independently in 1.534 seconds on another fresh PostgreSQL database (126 distinct passing methods across both runs). Migration consistency and Django system checks passed. All email/provider calls were mocked; no real recipients or production data were contacted.

The added coverage verifies exact raw-body Ed25519 signatures, a committed PostgreSQL authorization before HTTP dispatch, strict one-time callback digest/token/expiry and malformed-input rejection, concurrent callback claims (204/409), durable reset per-identity/global limits, secure fixed trusted reset URL, generic reset response, no acceptance without a claim, no substituted recipient or token, fail-closed relay origin and unknown transport handling. The receipt worker skips pre-cutoff invoices, rechecks active customer/immutable recipient/captured order and amount, sends only the real generated test-mode PDF with exact schema, respects concurrent claims, and holds uncertain deliveries without retry, even across transport configuration changes. Explicit provider-evidence reconciliation records rather than sends an email. Existing tests continue to cover legacy provider behavior, role authorization, checkout, stock reservations and PDF download.

The actual hosted relay and mailbox receipt must be verified separately. The service-local worker runs only when explicitly enabled and a timezone-aware activation cutoff is provided. No historical invoice email is sent by enabling relay mode.

The independent standalone Vercel relay source is archived at [`mail_relay/`](../mail_relay/README.md); its separate mock-only suite passed **6/6** tests in 0.193 seconds (signature tampering/schema, fixed reset and bounded invoice, claim-before-send/replay, claim HTTP contract and ambiguous SMTP).
