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

## Signed HTTPS relay (recommended when hosting blocks SMTP)

The CommerceHub-specific mail relay is not a general-purpose mail API. In relay mode, the web service signs requests with its private Ed25519 key, records a one-time request authorization in PostgreSQL, and calls the separately configured relay. The relay accepts only the exact signed allowlisted transactional request and must claim that authorization before contacting its verified SMTP sender. The web worker records provider acceptance only after the relay returns accepted and the claim is independently confirmed. Do not put private keys, provider credentials, invoices, or customer data into source control or logs.

Set `MAIL_RELAY_ENABLED=true` and `INVOICE_EMAIL_DELIVERY_ENABLED=true` only after verified relay configuration. Set a deliberate future-only activation boundary `INVOICE_EMAIL_NOT_BEFORE` to a time-zone-aware ISO 8601 value (for example, `2027-01-02T12:00:00Z`; use the actual activation time, not the example). Relay mode refuses to claim **any** invoice if the cutoff is missing or invalid, and selects only invoices issued on or after that instant. Records before the cutoff remain pending/downloadable and are not retroactively emailed. Backfill never queues old invoices. Before dispatch the worker verifies current active customer account, exact snapshot/recipient/current email, order status and matching successful payment amount/reference. No browser-supplied recipient, payment information or arbitrary attachment is accepted.

Run the service-local worker:
```sh
python manage.py send_invoice_emails --watch --interval 30 --limit 20
```
The worker polls continuously while the existing web service is awake, exits when stopped by its service supervisor, and uses PostgreSQL row claims to tolerate multiple processes. No extra paid service or keep-alive is needed. The legacy one-shot invocation still works. Do not enable additional schedulers unnecessarily. If the host sleeps, pending eligible records are picked up on a later wake. Email calls happen only outside payment transactions.

A definitive pre-send rejection known to be **unclaimed** may be retried with bounded exponential backoff (five attempts). Network failures, an uncertain response, interrupted claims, or anything indicating a possibly accepted message leaves the invoice delivery in `sending` (held for reconciliation); no automatic retries, no replacement request, no reset of the claim. Never use `--retry-stale` in relay mode (the command rejects it). A persistent transport discriminator prevents legacy workers or stale resets from reopening a relay claim even if configuration changes. Keep relay mode configured until all held records have been manually resolved. Review the relay and sender evidence first; after at least 30 minutes from the claim, record the verified outcome without transmitting another email:
```sh
python manage.py reconcile_invoice_email --invoice INV-0000000001 --outcome accepted --confirm-provider-evidence
# Or --outcome not-accepted when the provider confirms it was not accepted; stops further automated sends.
```
This command never sends email. Neither a pending nor an ambiguous record proves delivery, and a `sent` record proves provider acceptance only, not inbox receipt. If relay or SMTP credentials are not configured/verified, retain pending data and offer PDF download. Do not perform production sends during testing.

### Configuration boundary

On the Django service, supply these environment values securely:

- `MAIL_RELAY_URL`: exact HTTPS URL on the separately deployed CommerceHub Vercel project, ending in `/api/commercehub-mail`. Redirects are rejected.
- `MAIL_RELAY_PRIVATE_KEY`: standard base64 encoding of a fresh 32-byte Ed25519 private key. Keep it on Django only; its corresponding raw 32-byte public key is configured separately on the relay.
- `RELAY_CLAIM_TOKEN`: independent random ASCII secret (at least 32 characters), shared only with the relay; never use the signing key or Django secret as this credential.
- `EMAIL_PUBLIC_ORIGIN`: trusted exact HTTPS CommerceHub storefront origin, without path or slash. Password-reset links use this origin and keep UID/token in the URL fragment.
- `MAIL_RELAY_ENABLED=true` activates the two fixed transactional schemas; it does **not** enable invoice email by itself.
- `INVOICE_EMAIL_DELIVERY_ENABLED=true` and an explicit timezone-aware `INVOICE_EMAIL_NOT_BEFORE` activate the future-only invoice worker. Start after a verified controlled delivery.

The Vercel project must use the corresponding public key, the exact Django `/internal/mail-relay/claim/` callback URL, and the separate claim token; SMTP credentials are configured only in that project, not in Git. Rotate credentials independently. The callback accepts a single exact signed payload digest and UUID for at most 120 seconds, requires the bearer token and returns 204 only once. It stores no recipient, message body, PDF or reset token. Password resets preserve a generic response, with database-backed HMAC identity quotas (3 requests per normalized identity and 60 globally per UTC hour). These limits deliberately prioritize abuse reduction over guaranteed mail delivery under a reset flood. A reset SMTP/transport failure is not exposed to the user.

The existing `sh render-start.sh` starts the opt-in 30-second worker inside the existing web service, with at most five candidates per cycle and shutdown cleanup; it creates no extra paid service. A PDF is limited to 2 MiB for the relay; larger invoices remain privately downloadable. Verify actual provider acceptance and a controlled mailbox receipt before reporting end-to-end email delivery. Never send retrospective receipts on activation.
