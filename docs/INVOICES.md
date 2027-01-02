# Invoice receipts and email delivery

CommerceHub creates an immutable invoice snapshot and one durable outbox record in the same PostgreSQL transaction that verifies a successful payment, consumes stock and confirms an order. Failed/expired or reconciliation-only captures never create invoices. Replayed callbacks return the same existing records. The invoice is a test-mode payment receipt, **not a GST tax invoice**, and no real payment was made. Later refunds are reflected in order history rather than rewriting the original receipt.

Customers may download their own confirmed payment receipt from `GET /api/orders/<id>/invoice/`. Active administrators and super administrators can read the receipts as part of their order operations. Other customers receive a 404; unauthenticated requests are denied. The PDF is generated from a stored snapshot (product names/SKUs, unit prices, quantities, discount, total, immutable billing/shipping address and transaction reference); no external asset or service is needed. The bundled font supports Latin-script text; full Indic-script or complex-script shaping is not implemented. In multilingual deployments, configure and test suitable licensed fonts before relying on non-Latin names/addresses. Keep the private receipt out of public URLs, public files, and logs. PDF download works even if mail delivery is unavailable.

The order API exposes `invoice_available`, `invoice_url`, and `invoice_delivery_status` (pending, sending, failed, sent, or null when no email was queued). A sent state means the configured provider accepted the message, not separately verified inbox receipt.

## Configure a verified sender before sending

Invoice email delivery is disabled by default. New successful orders still create durable pending records. To enable delivery, set `INVOICE_EMAIL_DELIVERY_ENABLED=true` **only after** configuring a working transactional mail provider and verified sender. The existing SMTP configuration is supported on infrastructure that permits SMTP; like Railway Free/Trial/Hobby, Render Free restricts SMTP egress. Do not claim inbox delivery until it has actually been verified.

A verified HTTPS email provider avoids SMTP ports; the optional existing Resend backend supports PDF attachments and provider idempotency keys. Configure `DJANGO_EMAIL_BACKEND=accounts.email_backend.ResendEmailBackend`, a valid `RESEND_API_KEY` and verified `DJANGO_DEFAULT_FROM_EMAIL`. No provider signup or verification is automatic. No production credentials belong in Git.

After migrating, run a worker or authorised schedule every minute:
```sh
python manage.py send_invoice_emails --limit 20
```
Use the same trusted database, application settings and bounded email timeout as the web service. Delivery is outside the payment transaction. PostgreSQL row claims use `SELECT FOR UPDATE SKIP LOCKED`, so concurrent workers do not deliver the same record simultaneously. Failures record only a generic error; retries use exponential backoff (1, 2, 4, 8 minutes, up to five attempts). A stable Message-ID and provider idempotency key are reused. A process crash after provider acceptance but before recording success is inherently ambiguous; SMTP cannot guarantee exactly-once external delivery. Interrupted sending rows are not automatically retried. Review the provider first, then explicitly run `python manage.py send_invoice_emails --retry-stale` to retry interrupted sends older than 30 minutes (possible duplicates). Do not leave a configured worker unmonitored.

## Existing paid orders

Optional explicit backfill:
```sh
python manage.py backfill_invoices
```
This generates downloadable receipts for existing successfully paid/settled orders from retained order snapshots without queueing or sending retrospective emails. Re-running is idempotent. It does not alter existing orders, payments, stock, or customer profiles. For historical refunded payments, the original payment receipt shows the original charge; order history reflects later refunds.
