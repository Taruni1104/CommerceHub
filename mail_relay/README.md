# CommerceHub restricted transactional mail relay

Separate Vercel Python Function for CommerceHub only. No arbitrary mail endpoint. Deploy this directory as a distinct `commercehub-mail-relay` project; leave SacredMiles unchanged. No database or paid service is provisioned by this project.

## Environment (configure as private server-side values)

- `COMMERCEHUB_RELAY_PUBLIC_KEY`: standard base64 of the 32-byte Ed25519 public key. The distinct private key stays on Django only.
- `EMAIL_PUBLIC_ORIGIN`: exact trusted public HTTPS CommerceHub application origin, without a path.
- `COMMERCEHUB_CLAIM_URL`: exact HTTPS Django `/internal/mail-relay/claim/` URL.
- `RELAY_CLAIM_TOKEN`: distinct high-entropy URL-safe secret, at least 32 characters, identical to Django claim endpoint secret. No `=` padding.
- `SMTP_USERNAME` and `SMTP_PASSWORD`: CommerceHub's authorized Gmail SMTP username and dedicated app password, not the account password. SMTP is restricted to Gmail TLS port 465; `From` is the same as the SMTP username.
- `COMMERCEHUB_TEST_RECIPIENT`: set to the user's explicitly designated password-reset test mailbox. Password resets to any other address (or missing configuration) are rejected. Signed, durably claimed confirmed test-mode invoice receipts may use any valid registered-customer recipient; Django binds each receipt to the confirmed payment and invoice owner. Do not broaden password-reset delivery without explicit authorization.

Do not put any real credentials in source, API payloads, build logs, or source archives. Configure deployment environment before invoking real mail. A new relay project and endpoint must be verified to belong to the correct Vercel Hobby account. Confirm Vercel Function duration/runtime and plan limits before use. Never substitute a paid provider.

## HTTP protocol

`POST /api/commercehub-mail`, `Content-Type: application/json`; `X-CommerceHub-Signature` is standard base64 Ed25519 signature over the exact UTF-8 request bytes. All JSON keys are exact, with duplicate keys rejected. Maximum body ~2.8 MB.

```json
{"template":"password_reset","recipient":"fixture@example.test","issuedAt":1700000000,"requestId":"00000000-0000-4000-8000-000000000000","data":{"resetUrl":"https://commercehub.example.test/#uid=MQ&token=abc-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}}
```

Use current Unix seconds; request age must be <=120s and no more than 15s in future. Request ID is canonical UUIDv4. The reset URL must use the configured exact HTTPS origin, root path, and Django `#uid=...&token=...` fragment. No redirect or arbitrary links.

Invoice template `invoice_receipt` data keys: `invoiceNumber` (`INV-` + 10–18 digits), `orderRef` (`CH-` + 6–18 digits), `paymentMode` exactly `test`, `pdfBase64` strict canonical base64 of a PDF <=2 MiB with valid PDF header and EOF marker. Django must generate the attachment from its confirmed test-payment invoice outbox; relay does not fetch files or validate invoice ownership itself. Filename and text are fixed. No arbitrary attachment URL, sender, subject or body.

Before SMTP, relay uses HTTPS callback to the configured Django claim endpoint, never follows redirects, with bearer `RELAY_CLAIM_TOKEN` and JSON exactly `{requestId,bodySha256}` (SHA256 of raw signed bytes). Only HTTP 204 authorizes SMTP. Django must atomically claim previously staged unique UUID + digest + unexpired request. Replay must fail, including across function instances. The relay has no retry loop or process-local dedup workaround.

HTTP 200 `{status:"accepted"}` indicates the SMTP server accepted the message, not that it was received. HTTP 401/413/422 reject before claim. HTTP 409 denotes denied/replayed claim (earlier delivery may exist). HTTP 503 means claim/config unavailable; request may have been claimed; HTTP 502 is an ambiguous SMTP outcome. Network failure/timeout also unknown. Never automatically retry an uncertain request with a fresh ID. Check durable state and reconcile manually. A new application request explicitly requested by the account owner is distinct from retrying the same send.

## Verification

Run `python -m unittest discover -s tests -v` after installing requirements. All tests are local, generated ephemeral keys and mock SMTP/claim endpoints. No external email is sent.

Before permitting a real send, verify the deployed function rejects unsigned and malformed requests, the claim endpoint is live and fails closed, and Django fully integrates staging/claim. Then an explicitly approved test only to the designated mailbox can be initiated from the application; confirm provider acceptance and separately check receipt in that mailbox. Do not call the relay with arbitrary credentials or a forged successful invoice.
