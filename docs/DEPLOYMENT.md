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
