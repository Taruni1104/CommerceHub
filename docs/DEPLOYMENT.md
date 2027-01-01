# CommerceHub Deployment

CommerceHub has a production-oriented Dockerfile, PostgreSQL configuration and local Compose topology; this is a deployment guide, not a claim of a live deployment.

## Local Docker Compose

Copy .env.example to .env and replace each placeholder with a strong local-only secret/password. Run `docker compose up --build -d`. Services: PostgreSQL, one-shot migrate/collectstatic, Gunicorn web, Nginx on 8080 and a reservation-expiry worker that runs `python manage.py expire_reservations` every 60 seconds. Named database, static and media volumes persist. Inspect `docker compose ps` and `/health/`. The latest PostgreSQL test suite and static collection passed independently, but Docker Compose itself was not rerun.

Use Django debug mode only for local HTTP development; production cookies require HTTPS. Never commit .env.

## Production candidate: dedicated Railway project

Use a separate project and database; do not share an unrelated application database. The Dockerfile builds collected static assets with build-only settings and starts Gunicorn on the platform's PORT (8000 fallback); WhiteNoise serves static files in a standalone app container. The local Compose Nginx service is not automatically provisioned by a GitHub deployment.

1. Create a dedicated Django service from the reviewed GitHub branch and a private PostgreSQL service. Configure PostgreSQL persistent storage and backups.
2. Set POSTGRES_HOST/PORT/DB/USER/PASSWORD to private database service references instead of manually copying secret values. Set DJANGO_DEBUG=false, strong DJANGO_SECRET_KEY, DJANGO_ALLOWED_HOSTS to the actual deployment hostname and DJANGO_CSRF_TRUSTED_ORIGINS to the HTTPS origin. Keep secret values outside Git.
3. Configure `python manage.py migrate --noinput` as a controlled pre-deploy command. Build-time static collection is already in the Dockerfile. Attach persistent media volume at /app/media if using uploaded media. Do not store permanent data only in the app container.
4. Configure HTTP health check at /health/ (checks DB using SELECT 1). Add HTTPS public domain and validate login/session cookies, API docs and media access.
5. Configure the expiry command as a dedicated worker or supported cron service; validate pending orders actually expire. Railway cron/always-on availability depends on plan.
6. Configure SMTP variables and verify password reset email in staging. Leave SIMULATED_WEBHOOK_SECRET unset unless intentionally enabling the signed external mock callback; authenticated own-order simulation works without real gateway credentials.
7. Verify deployment status, database persistence, local and public entry points, admin permissions and representative checkout/post-payment flow with synthetic test data. Provide temporary evaluator credentials securely, never via public GitHub README.

## Cost and persistence

Hosting plans and free credits can change; confirm [Railway pricing](https://docs.railway.com/pricing), [volume docs](https://docs.railway.com/volumes) and [pre-deploy commands](https://docs.railway.com/deployments/pre-deploy-command) before creating resources. Free usage may sleep or stop when credits are exhausted; an always-on worker or provider cron may require a paid plan. Verify access remains available for the evaluator's review window and confirm any billable storage/compute in advance.

No production CommerceHub URL or provider credentials have been verified. Public deployment remains outstanding.

## Railway standalone Docker deployment (test payment integration)

The Dockerfile already builds static assets and binds Gunicorn to Railway's
`PORT`. Attach a PostgreSQL service and use its scoped reference rather than
copying credentials into GitHub. Set the variables below in the **web service**:

| Variable | Purpose |
|---|---|
| `DJANGO_SECRET_KEY` | Long random application secret, never committed |
| `DJANGO_DEBUG` | `false` |
| `DJANGO_ALLOWED_HOSTS` | Exact public hostname(s); Railway health probe hostname is recognized when `RAILWAY_ENVIRONMENT` is present |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Exact HTTPS frontend origin |
| `DATABASE_URL` | Railway PostgreSQL's actual service reference, e.g. `${{Postgres.DATABASE_URL}}` (use actual service name) |
| `DJANGO_MEDIA_ROOT` | `/app/media` (attach persistent Railway volume at this path) |
| `PAYMENT_PROVIDER` | `razorpay` for test mode; `mock` explicitly for local simulation; otherwise disabled |
| `RAZORPAY_KEY_ID` | Test key beginning `rzp_test_` |
| `RAZORPAY_KEY_SECRET` | Test secret (server only) |
| `RAZORPAY_WEBHOOK_SECRET` | Separate optional webhook secret, not the API secret |
| `EMAIL_PUBLIC_ORIGIN` | Exact public HTTPS origin used in password reset links |
| `DJANGO_EMAIL_BACKEND` | SMTP default or `accounts.email_backend.ResendEmailBackend` |
| `DJANGO_DEFAULT_FROM_EMAIL` | Verified mail sender |

Use Railway pre-deploy command `python manage.py migrate --noinput`, including
payments migration 0002. Configure health check `/health/`. Seed demonstration
data only once if desired; do not seed/recreate existing customer records on
every restart. Keep the reservation sweep scheduled; for a single server,
`python manage.py expire_reservations` can be run periodically from a separately
configured job (check `manage.py help` for the command). A database-backed
health response does not imply payment or email credentials have been verified.

For local Gmail SMTP (or infrastructure permitting outbound SMTP), use
`DJANGO_EMAIL_HOST=smtp.gmail.com`, `DJANGO_EMAIL_PORT=465`,
`DJANGO_EMAIL_USE_SSL=true`, `DJANGO_EMAIL_USE_TLS=false`,
`DJANGO_EMAIL_HOST_USER`, `DJANGO_EMAIL_HOST_PASSWORD` (application password),
and a matching sender. Railway Free/Trial/Hobby outbound SMTP may be blocked;
do not report successful email until an actual inbox receipt is verified.
The alternative HTTPS Resend backend requires a valid `RESEND_API_KEY` and
verified `DJANGO_DEFAULT_FROM_EMAIL`; no provider signup or sender verification
is automated by this code. No reset token or provider response is written to
logs/API output. New reset links use URL fragments rather than server-visible
query strings. Configure the trusted public origin to enable production sends.

Product images are re-encoded into generated JPEG/PNG/WebP files, stored only
under `products/`, validated by content and size, and served by a Django route
for active registered products with MIME and nosniff headers. Attach a volume;
without it, uploads will disappear on container replacement.

Razorpay checkout is **TEST MODE only**, with INR subunits calculated from the
server's order total. The browser receives only the public key/order reference.
The server verifies the HMAC against the stored provider order and fetches the
captured payment, requiring exact ID/order/amount/currency/status. The optional
`payment.captured` webhook is `/api/payments/razorpay/webhook/`; verify the raw
body using a separate dashboard-configured webhook secret. A retry does not
consume stock twice. A genuine test capture after stock has expired enters
`review` and needs manual reconciliation, not fulfillment. Configure automatic
capture in the Razorpay TEST dashboard. Real-money keys are rejected. Gateway
refunds must be reconciled in the provider dashboard; simulated local refunds
do not mark provider payments refunded. No live charge or live provider delivery
was performed during development.

## Render free evaluation deployment

Use the root `render.yaml` Blueprint to create one free Docker web service and a dedicated free PostgreSQL database. Confirm both resources show **Free** before applying; do not select a paid plan or cron. For an existing manually created web service, set Docker Command to `sh render-start.sh`, health check to `/health/`, and use the dedicated database's **internal** connection URL in `DATABASE_URL`. The script runs migrations before serving traffic (free services do not support pre-deploy commands), sweeps expired reservations on startup and every minute while the process is awake, and starts Gunicorn on Render's `PORT`. Static assets are collected during Docker build. Render's exact `RENDER_EXTERNAL_HOSTNAME` automatically configures allowed hosts, CSRF and reset origin; custom domains require explicit origins. Do not run concurrent deployments against the same fresh database.

During initial setup supply a private evaluator email and strong unique password in `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD`. Both must be set or omitted. Set `BOOTSTRAP_DEMO_CATALOG=true` to create three clearly labeled sample products. The bootstrap does not modify existing user passwords/roles or replenish stock on restarts. Remove both bootstrap credential variables and turn catalog bootstrap off after successful initial setup. Share evaluator credentials privately, never in the repo, screenshots, or public submission. Customers can register using their own test email. Set `PAYMENT_PROVIDER=razorpay` and private `RAZORPAY_KEY_ID`/`RAZORPAY_KEY_SECRET` for test checkout; optionally set a separate `RAZORPAY_WEBHOOK_SECRET`. Never enter live keys.

Free Render has limitations: [free hosting rules](https://render.com/docs/free) specify sleep after inactivity, ephemeral web storage (uploaded images do **not** survive restarts), SMTP ports 25/465/587 blocked, and free PostgreSQL expiration after 30 days. Use the existing HTTPS Resend email backend only with a verified sender and valid API key; otherwise email delivery is not verified. The in-process reservation sweep pauses while Render sleeps, catches up upon wake and must not be represented as a guaranteed always-on cron. Persistent image storage requires a different storage design or paid disk; do not upload anything required for evaluation durability. Document the evaluator review window, make a database backup before expiration and verify end-to-end HTTPS, account, catalogue, inventory and payment flows after deployment. This configuration itself has not provisioned any Render resource.
