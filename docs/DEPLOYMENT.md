# CommerceHub Deployment

## Local Docker

`docker compose up --build -d` starts PostgreSQL, one-shot migrate, one-shot collectstatic, Gunicorn web, and Nginx. `docker compose ps` verifies services. Nginx exposes port 8080.

## Persistence

- `postgres_data` persistent PostgreSQL data.
- `static_data` static files.
- `media_data` uploads.
- Never rely on container filesystem for permanent uploads.

## Controlled migrations

The `migrate` service runs once and web depends on successful completion. Web workers do not run migrations on every startup.

## HTTPS

Nginx forwards `X-Forwarded-Proto`. Production HTTPS termination should be configured by the cloud provider/load balancer. Secure cookies are enabled when `DJANGO_DEBUG=false`.

## Public deployment

No public URL or provider claim is made. A verified cloud account/provider and credentials are required. Provider pricing/current requirements must be checked before selection. Paid persistent PostgreSQL/storage may be required.

## Environment

Set `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `POSTGRES_*`. Never commit `.env`.
