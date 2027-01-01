#!/bin/sh
set -eu
# Free Render does not provide pre-deploy commands. Run idempotent migration on startup.
python manage.py migrate --noinput
python manage.py bootstrap_evaluation
python manage.py expire_reservations
# Sweep while the app is awake. Render may sleep; startup sweep catches up after wake.
# No public keep-alive requests or separate billable cron service.
(while sleep 60; do python manage.py expire_reservations || echo 'Reservation sweep failed; retrying in 60 seconds.' >&2; done) &
SWEEP_PID=$!
trap 'kill "$SWEEP_PID" 2>/dev/null || true' EXIT
# One Gunicorn worker with threads fits the free instance; no password passed via CLI.
gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-10000}" --workers 1 --threads 4 --timeout 60 &
WEB_PID=$!
trap 'kill "$WEB_PID" 2>/dev/null || true; kill "$SWEEP_PID" 2>/dev/null || true' INT TERM
wait "$WEB_PID"
