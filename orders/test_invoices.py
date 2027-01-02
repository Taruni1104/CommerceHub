"""Invoice regression cases; no external provider or SMTP traffic."""
import base64
import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch

from django.core import mail
from django.core.management import call_command
from django.db import close_old_connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User, UserAddress
from cart.models import Cart, CartItem
from catalog.models import Category, Product
from inventory.models import Inventory, StockReservation
from orders.invoices import _claim_next, issue_invoice, send_one_invoice, render_invoice_pdf
from orders.models import Invoice, InvoiceEmail
from orders.services import checkout
from payments.models import Payment
from payments.services import initiate_payment, process_payment_event


def paid_fixture():
    user = User.objects.create_user(email="buyer@example.test", username="buyer", password="Synthetic!Strong-205")
    address = UserAddress.objects.create(user=user, line1="Testing <markup> & address", city="Chennai",
                                        state="Tamil Nadu", postal_code="600001", country="India")
    category = Category.objects.create(name="Test", slug="invoice-test")
    product = Product.objects.create(name="Synthetic <item>", sku="BILL-001", category=category, price=Decimal("125.50"))
    Inventory.objects.create(product=product, on_hand=10)
    cart = Cart.objects.create(user=user)
    CartItem.objects.create(cart=cart, product=product, quantity=2)
    order = checkout(user=user, idempotency_key="bill-checkout-1", billing_address=address, shipping_address=address)
    payment = initiate_payment(order=order)
    return user, order, payment, product, address


def succeed(payment, key="invoice-paid"):
    return process_payment_event(transaction_reference=payment.transaction_reference, status="succeeded",
                                 event_identifier=key, payload={})


@override_settings(PAYMENT_PROVIDER="mock", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class InvoiceTests(TestCase):
    def setUp(self):
        self.user, self.order, self.payment, self.product, self.address = paid_fixture()
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.path = f"/api/orders/{self.order.pk}/invoice/"

    def test_paid_confirmed_invoice_snapshot_download_and_access_controls(self):
        self.assertEqual(self.client.get(self.path).status_code, 404)
        self.assertFalse(self.client.get(f"/api/orders/{self.order.pk}/").data["invoice_available"])
        succeed(self.payment)
        succeed(self.payment)  # same event replay
        succeed(self.payment, "invoice-paid-repeat")  # duplicate success with a second event ID
        self.assertEqual(Invoice.objects.count(), 1)
        self.assertEqual(InvoiceEmail.objects.count(), 1)
        invoice = Invoice.objects.get()
        self.assertEqual(invoice.snapshot["total"], "251.00")
        self.assertEqual(invoice.snapshot["items"][0]["quantity"], 2)
        self.assertEqual(invoice.snapshot["billing"]["line1"], self.address.line1)
        self.product.name = "Changed product"
        self.product.price = 500
        self.product.save()
        self.address.line1 = "Changed address"
        self.address.save()
        invoice.refresh_from_db()
        self.assertEqual(invoice.snapshot["items"][0]["product_name_snapshot"], "Synthetic <item>")
        self.assertEqual(invoice.snapshot["billing"]["line1"], "Testing <markup> & address")
        detail = self.client.get(f"/api/orders/{self.order.pk}/").data
        self.assertTrue(detail["invoice_available"])
        self.assertEqual(detail["invoice_url"], self.path)
        self.assertEqual(detail["invoice_delivery_status"], "pending")
        pdf = self.client.get(self.path)
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF-"))
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        self.assertIn(".pdf", pdf["Content-Disposition"])
        self.assertIn("no-store", pdf["Cache-Control"])
        self.assertEqual(pdf.content, render_invoice_pdf(invoice))  # stable retry attachment
        if shutil.which("pdftotext"):
            extracted = subprocess.run(["pdftotext", "-", "-"], input=pdf.content,
                                       capture_output=True, check=True).stdout.decode("utf-8")
            self.assertIn("Synthetic <item>", extracted)
            self.assertIn("Testing <markup> & address", extracted)
            self.assertIn("INR 251.00", extracted)
            self.assertIn("TEST MODE", extracted)
        other = User.objects.create_user(email="other@example.test", username="other", password="Synthetic!Strong-205")
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get(self.path).status_code, 404)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(self.path).status_code, 403)
        admin = User.objects.create_user(email="staff@example.test", username="staff", password="Synthetic!Strong-205", role="admin")
        self.client.force_authenticate(admin)
        self.assertEqual(self.client.get(self.path).status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    def test_failed_payment_never_creates_invoice_or_email(self):
        process_payment_event(transaction_reference=self.payment.transaction_reference, status="failed",
                              event_identifier="invoice-failure", payload={})
        self.assertFalse(Invoice.objects.exists())
        self.assertFalse(InvoiceEmail.objects.exists())
        self.assertEqual(self.client.get(self.path).status_code, 404)

    def test_late_provider_capture_never_creates_invoice_or_email(self):
        self.payment.provider = "razorpay"
        self.payment.save(update_fields=["provider"])
        StockReservation.objects.filter(order=self.order).update(expires_at=timezone.now() - timedelta(minutes=1))
        process_payment_event(transaction_reference=self.payment.transaction_reference, status="succeeded",
                              event_identifier="late-capture", payload={}, provider="razorpay",
                              gateway_payment_id="pay_test_invoice_late")
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "review")
        self.assertFalse(Invoice.objects.exists())
        self.assertFalse(InvoiceEmail.objects.exists())

    def test_invoice_and_outbox_roll_back_with_payment(self):
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                succeed(self.payment)
                raise RuntimeError("synthetic rollback")
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "pending")
        self.assertFalse(Invoice.objects.exists())
        self.assertFalse(InvoiceEmail.objects.exists())

    def test_disabled_delivery_retains_pending_and_failure_retry_sends_once(self):
        succeed(self.payment)
        with override_settings(INVOICE_EMAIL_DELIVERY_ENABLED=False):
            self.assertEqual(send_one_invoice(), "disabled")
        row = InvoiceEmail.objects.get()
        self.assertEqual(row.status, "pending")
        self.assertEqual(row.attempts, 0)
        with override_settings(INVOICE_EMAIL_DELIVERY_ENABLED=True):
            with patch("orders.invoices.EmailMessage.send", side_effect=OSError("sensitive provider data")):
                self.assertEqual(send_one_invoice(), "failed")
            row.refresh_from_db()
            self.assertEqual(row.status, "failed")
            self.assertNotIn("sensitive", row.last_error)
            self.assertGreater(row.next_attempt_at, timezone.now())
            self.assertEqual(send_one_invoice(), "empty")
            InvoiceEmail.objects.filter(pk=row.pk).update(next_attempt_at=timezone.now() - timedelta(seconds=1))
            self.assertEqual(send_one_invoice(), "sent")
            self.assertEqual(send_one_invoice(), "empty")
        row.refresh_from_db()
        self.assertEqual(row.status, "sent")
        self.assertEqual(row.attempts, 2)
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, [self.user.email])
        self.assertEqual(message.attachments[0].mimetype, "application/pdf")
        self.assertTrue(message.attachments[0].content.startswith(b"%PDF-"))
        self.assertIn("Message-ID", message.extra_headers)

    @override_settings(INVOICE_EMAIL_DELIVERY_ENABLED=True, EMAIL_BACKEND="accounts.email_backend.ResendEmailBackend",
                       RESEND_API_KEY="synthetic-only", DEFAULT_FROM_EMAIL="verified@example.test")
    def test_https_provider_attachment_and_stable_key(self):
        succeed(self.payment)
        with patch("accounts.email_backend.urlopen") as provider:
            provider.return_value.__enter__.return_value.read.return_value = b'{"id":"synthetic-id"}'
            self.assertEqual(send_one_invoice(), "sent")
            request = provider.call_args.args[0]
            payload = json.loads(request.data)
        self.assertEqual(payload["to"], [self.user.email])
        self.assertEqual(len(payload["attachments"]), 1)
        self.assertTrue(base64.b64decode(payload["attachments"][0]["content"]).startswith(b"%PDF-"))
        self.assertIn("commercehub-invoice-", request.get_header("Idempotency-key"))

    def test_backfill_existing_payment_only_no_retrospective_email(self):
        succeed(self.payment)
        InvoiceEmail.objects.all().delete()
        Invoice.objects.all().delete()
        call_command("backfill_invoices")
        call_command("backfill_invoices")
        self.assertEqual(Invoice.objects.count(), 1)
        self.assertFalse(InvoiceEmail.objects.exists())
        self.assertEqual(self.client.get(self.path).status_code, 200)


@override_settings(PAYMENT_PROVIDER="mock")
class ConcurrentInvoiceTests(TransactionTestCase):
    def test_concurrent_payment_events_and_outbox_claims(self):
        _, _, payment, _, _ = paid_fixture()
        gate = Barrier(2)
        def event(n):
            close_old_connections()
            try:
                gate.wait(timeout=10)
                succeed(payment, f"invoice-concurrent-{n}")
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(event, [1, 2]))
        self.assertEqual(Invoice.objects.count(), 1)
        self.assertEqual(InvoiceEmail.objects.count(), 1)
        gate = Barrier(2)
        def claim(_):
            close_old_connections()
            try:
                gate.wait(timeout=10)
                return _claim_next()
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = list(pool.map(claim, [1, 2]))
        self.assertEqual(sum(claim is not None for claim in claims), 1)
        self.assertEqual(InvoiceEmail.objects.get().attempts, 1)
