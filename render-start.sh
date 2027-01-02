#!/bin/sh
set -eu
# Free Render does not provide pre-deploy commands. Run idempotent migration on startup.
python manage.py migrate --noinput
python manage.py bootstrap_evaluation
python manage.py expire_reservations
# Sweep only while the application is awake; no extra service or keep-alive requests.
# The invoice worker is opt-in and uses the existing database/outbox. No replay of
# historical receipts: the operator must configure an explicit aware cutoff.
(while sleep 60; do python manage.py expire_reservations || echo 'Reservation sweep failed; retrying in 60 seconds.' >&2; done) &
SWEEP_PID=$!
MAIL_PID=
WEB_PID=
cleanup() {
    [ -z "$WEB_PID" ] || kill "$WEB_PID" 2>/dev/null || true
    [ -z "$MAIL_PID" ] || kill "$MAIL_PID" 2>/dev/null || true
    kill "$SWEEP_PID" 2>/dev/null || true
    [ -z "$WEB_PID" ] || wait "$WEB_PID" 2>/dev/null || true
    [ -z "$MAIL_PID" ] || wait "$MAIL_PID" 2>/dev/null || true
    wait "$SWEEP_PID" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
if [ "${MAIL_RELAY_ENABLED:-false}" = "true" ] && [ "${INVOICE_EMAIL_DELIVERY_ENABLED:-false}" = "true" ]; then
    python manage.py send_invoice_emails --watch --interval 30 --limit 5 &
    MAIL_PID=$!
fi
# One Gunicorn worker with threads fits the free instance; no password passed via CLI.
gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-10000}" --workers 1 --threads 4 --timeout 60 &
WEB_PID=$!
wait "$WEB_PID"
