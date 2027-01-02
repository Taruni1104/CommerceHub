"""Isolated PostgreSQL and HTTP boundary tests; no actual mail is sent."""
import base64
import hashlib
import json
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption
from django.contrib.auth.tokens import default_token_generator
from django.test import Client, TransactionTestCase, override_settings
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIClient

from accounts.mail_relay import RelayRejected, _NoRedirect, send_password_reset
from accounts.models import MailRelayRequest, User

RELAY_URL = "https://commercehub-mail-test.vercel.app/api/commercehub-mail"
ORIGIN = "https://commerce.example.test"
KEY = Ed25519PrivateKey.generate()
CLAIM_TOKEN = "synthetic-claim-credential-not-production-32chars"


@override_settings(MAIL_RELAY_ENABLED=True, MAIL_RELAY_URL=RELAY_URL,
                   MAIL_RELAY_PRIVATE_KEY=base64.b64encode(KEY.private_bytes(
                       Encoding.Raw, PrivateFormat.Raw, NoEncryption())).decode("ascii"),
                   RELAY_CLAIM_TOKEN=CLAIM_TOKEN, EMAIL_PUBLIC_ORIGIN=ORIGIN)
class SignedRelayTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="testcustomer", email="reset@example.test",
                                             password="StrongPassword123!")
        self.uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        self.token = default_token_generator.make_token(self.user)

    def fake_relay(self, req, timeout, *, claim=True):
        self.assertEqual(req.full_url, RELAY_URL)
        self.assertEqual(req.get_method(), "POST")
        signature = base64.b64decode(req.get_header("X-commercehub-signature"))
        KEY.public_key().verify(signature, req.data)
        payload = json.loads(req.data)
        self.assertEqual(set(payload), {"template", "recipient", "issuedAt", "requestId", "data"})
        self.assertEqual(payload["template"], "password_reset")
        self.assertEqual(payload["recipient"], self.user.email)
        self.assertEqual(set(payload["data"]), {"resetUrl"})
        self.assertTrue(payload["data"]["resetUrl"].startswith(ORIGIN + "/#uid=" + self.uid + "&token="))
        registered = MailRelayRequest.objects.get(request_id=payload["requestId"])
        self.assertIsNone(registered.claimed_at)
        if claim:
            response = Client().post("/internal/mail-relay/claim/", data=json.dumps({
                "requestId": payload["requestId"], "bodySha256": hashlib.sha256(req.data).hexdigest(),
            }), content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {CLAIM_TOKEN}")
            self.assertEqual(response.status_code, 204)
        response = MagicMock()
        response.__enter__.return_value.getcode.return_value = 200
        response.__enter__.return_value.read.return_value = b'{"status":"accepted"}'
        return response

    @patch("accounts.mail_relay.build_opener")
    def test_reset_exact_signed_body_and_committed_claim_generic_response(self, opener):
        opener.return_value.open.side_effect = self.fake_relay
        response = APIClient().post("/api/auth/password/reset/",
                                    {"email": self.user.email}, format="json")
        missing = APIClient().post("/api/auth/password/reset/",
                                   {"email": "missing@example.test"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, missing.data)
        self.assertNotIn("token", str(response.data))
        self.assertEqual(MailRelayRequest.objects.filter(claimed_at__isnull=False).count(), 1)
        self.assertEqual(opener.return_value.open.call_count, 1)
        self.assertIsInstance(opener.call_args.args[0], _NoRedirect)

    @patch("accounts.mail_relay.build_opener")
    def test_accepted_without_claim_is_not_accepted(self, opener):
        from accounts.mail_relay import RelayAmbiguous
        opener.return_value.open.side_effect = lambda req, timeout: self.fake_relay(req, timeout, claim=False)
        with self.assertRaises(RelayAmbiguous):
            send_password_reset(self.user, self.uid, self.token, self.user.email)
        self.assertEqual(MailRelayRequest.objects.filter(claimed_at__isnull=True).count(), 1)

    @patch("accounts.mail_relay.build_opener")
    def test_definitive_rejection_only_when_unclaimed(self, opener):
        opener.return_value.open.side_effect = HTTPError(RELAY_URL, 422, "private details", {}, None)
        with self.assertRaises(RelayRejected) as error:
            send_password_reset(self.user, self.uid, self.token, self.user.email)
        self.assertNotIn("private", str(error.exception))

    @patch("accounts.mail_relay.build_opener")
    def test_network_unknown_with_no_retries_or_sensitive_logs(self, opener):
        from accounts.mail_relay import RelayAmbiguous
        opener.return_value.open.side_effect = TimeoutError("private-token-detail")
        with self.assertRaises(RelayAmbiguous) as error:
            send_password_reset(self.user, self.uid, self.token, self.user.email)
        self.assertNotIn("private-token", str(error.exception))
        self.assertEqual(opener.return_value.open.call_count, 1)

    @patch("accounts.mail_relay.build_opener")
    def test_recipient_and_token_cannot_be_substituted(self, opener):
        for uid, token, recipient in ((self.uid, self.token, "other@example.test"),
                                      (self.uid, self.token + "0", self.user.email),
                                      ("invalid", self.token, self.user.email)):
            with self.assertRaises(RelayRejected):
                send_password_reset(self.user, uid, token, recipient)
        opener.assert_not_called()
        self.assertFalse(MailRelayRequest.objects.exists())

    @override_settings(MAIL_RELAY_URL="https://other.example.test/anything")
    @patch("accounts.mail_relay.build_opener")
    def test_relay_host_and_path_fail_closed(self, opener):
        with self.assertRaises(RelayRejected):
            send_password_reset(self.user, self.uid, self.token, self.user.email)
        opener.assert_not_called()

    @override_settings(PAYMENT_PROVIDER="mock", INVOICE_EMAIL_DELIVERY_ENABLED=True)
    @patch("accounts.mail_relay.build_opener")
    def test_confirmed_payment_worker_signs_exact_pdf_and_claims_once(self, opener):
        from datetime import timedelta
        from orders.test_invoices import paid_fixture, succeed
        from orders.models import Invoice, InvoiceEmail
        from orders.invoices import render_invoice_pdf, send_one_invoice
        from accounts.mail_relay import send_invoice

        customer, order, payment, _, _ = paid_fixture()
        succeed(payment)
        invoice = Invoice.objects.get()
        job = InvoiceEmail.objects.get()
        pdf = render_invoice_pdf(invoice)

        def fake_invoice_relay(req, timeout):
            KEY.public_key().verify(base64.b64decode(req.get_header("X-commercehub-signature")), req.data)
            payload = json.loads(req.data)
            self.assertEqual(payload["template"], "invoice_receipt")
            self.assertEqual(payload["recipient"], customer.email)
            self.assertEqual(payload["data"], {
                "invoiceNumber": invoice.number, "orderRef": invoice.snapshot["order_ref"],
                "paymentMode": "test", "pdfBase64": base64.b64encode(pdf).decode("ascii"),
            })
            result = Client().post("/internal/mail-relay/claim/", data=json.dumps({
                "requestId": payload["requestId"], "bodySha256": hashlib.sha256(req.data).hexdigest(),
            }), content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {CLAIM_TOKEN}")
            self.assertEqual(result.status_code, 204)
            response = MagicMock()
            response.__enter__.return_value.getcode.return_value = 200
            response.__enter__.return_value.read.return_value = b'{"status":"accepted"}'
            return response

        job.recipient = "different@example.test"
        with self.assertRaises(RelayRejected):
            send_invoice(job, pdf)
        job.refresh_from_db()
        with self.assertRaises(RelayRejected):
            send_invoice(job, b"bad-file")
        opener.assert_not_called()
        opener.return_value.open.side_effect = fake_invoice_relay
        with self.settings(INVOICE_EMAIL_NOT_BEFORE=(invoice.issued_at - timedelta(seconds=1)).isoformat()):
            self.assertEqual(send_one_invoice(), "sent")
            self.assertEqual(send_one_invoice(), "empty")
        self.assertEqual(opener.return_value.open.call_count, 1)
        job.refresh_from_db()
        self.assertEqual(job.status, "sent")
        self.assertEqual(MailRelayRequest.objects.filter(claimed_at__isnull=False).count(), 1)
