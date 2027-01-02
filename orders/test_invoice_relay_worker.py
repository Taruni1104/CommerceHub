"""Relay worker safety: all delivery calls mocked; no network."""
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from accounts.mail_relay import RelayAmbiguous, RelayRejected
from orders.invoices import (
    MAX_ATTEMPTS, reconcile_relay_invoice, retry_stale_invoice_emails, send_one_invoice,
)
from orders.models import Invoice, InvoiceEmail
from orders.test_invoices import paid_fixture, succeed


@override_settings(PAYMENT_PROVIDER="mock", MAIL_RELAY_ENABLED=True, INVOICE_EMAIL_DELIVERY_ENABLED=True)
class InvoiceRelayWorkerTests(TestCase):
    def setUp(self):
        self.user, self.order, self.payment, _, _ = paid_fixture()
        succeed(self.payment)
        self.invoice = Invoice.objects.get()
        self.job = InvoiceEmail.objects.get()
        self.cutoff = self.invoice.issued_at - timedelta(seconds=1)

    def test_cutoff_mandatory_and_old_queue_never_claimed(self):
        for invalid in ("", "2027-01-02", "2027-01-02T12:00:00", "wrong"):
            with self.settings(INVOICE_EMAIL_NOT_BEFORE=invalid):
                with patch("accounts.mail_relay.send_invoice") as relay:
                    self.assertEqual(send_one_invoice(), "relay-unconfigured")
                    relay.assert_not_called()
                    with self.assertRaises(CommandError):
                        call_command("send_invoice_emails")
        with self.settings(INVOICE_EMAIL_NOT_BEFORE=(self.invoice.issued_at + timedelta(seconds=1)).isoformat()):
            with patch("accounts.mail_relay.send_invoice") as relay:
                self.assertEqual(send_one_invoice(), "empty")
                relay.assert_not_called()
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, "pending")
        self.assertEqual(self.job.attempts, 0)

    def test_future_success_only_once_and_no_legacy_email(self):
        with self.settings(INVOICE_EMAIL_NOT_BEFORE=self.cutoff.isoformat()):
            with patch("accounts.mail_relay.send_invoice", return_value=True) as relay, patch("orders.invoices.EmailMessage.send") as legacy:
                self.assertEqual(send_one_invoice(), "sent")
                self.assertEqual(send_one_invoice(), "empty")
                relay.assert_called_once()
                delivery, pdf = relay.call_args.args
                self.assertEqual(delivery.recipient, self.user.email)
                self.assertTrue(pdf.startswith(b"%PDF-"))
                legacy.assert_not_called()
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, "sent")
        self.assertEqual(self.job.attempts, 1)
        self.assertIsNotNone(self.job.sent_at)

    def test_ambiguous_never_retried_and_manual_reconcile_no_send(self):
        with self.settings(INVOICE_EMAIL_NOT_BEFORE=self.cutoff):
            with patch("accounts.mail_relay.send_invoice", side_effect=RelayAmbiguous("private provider response")) as relay:
                self.assertEqual(send_one_invoice(), "ambiguous")
                self.assertEqual(send_one_invoice(), "empty")
                relay.assert_called_once()
            self.job.refresh_from_db()
            self.assertEqual(self.job.status, "sending")
            self.assertNotIn("private provider response", self.job.last_error)
            self.assertTrue(self.job.claim_token)
            self.assertIsNone(self.job.sent_at)
            self.assertEqual(self.job.attempts, 1)
            with self.assertRaises(ValueError):
                retry_stale_invoice_emails()
            with self.assertRaises(CommandError):
                call_command("send_invoice_emails", retry_stale=True)
            with self.assertRaises(ValueError):
                reconcile_relay_invoice(self.invoice.number, "accepted")
            InvoiceEmail.objects.filter(pk=self.job.pk).update(claimed_at=timezone.now() - timedelta(minutes=31))
            # Configuration changes cannot reopen a relay claim as a legacy send.
            with self.settings(MAIL_RELAY_ENABLED=False):
                self.assertEqual(retry_stale_invoice_emails(), 0)
                self.assertEqual(send_one_invoice(), "empty")
            with patch("accounts.mail_relay.send_invoice") as relay:
                self.assertEqual(send_one_invoice(), "empty")
                with self.assertRaises(CommandError):
                    call_command("reconcile_invoice_email", invoice=self.invoice.number, outcome="accepted")
                call_command("reconcile_invoice_email", invoice=self.invoice.number, outcome="accepted", confirm_provider_evidence=True)
                relay.assert_not_called()
            self.job.refresh_from_db()
            self.assertEqual(self.job.status, "sent")
            self.assertEqual(self.job.attempts, MAX_ATTEMPTS)

    def test_definitive_unclaimed_rejection_bounded_retry(self):
        with self.settings(INVOICE_EMAIL_NOT_BEFORE=self.cutoff):
            with patch("accounts.mail_relay.send_invoice", side_effect=RelayRejected("sensitive")) as relay:
                for count in range(MAX_ATTEMPTS):
                    self.assertEqual(send_one_invoice(), "failed")
                    self.assertEqual(send_one_invoice(), "empty")
                    InvoiceEmail.objects.filter(pk=self.job.pk).update(next_attempt_at=timezone.now() - timedelta(seconds=1))
                self.assertEqual(send_one_invoice(), "empty")
                self.assertEqual(relay.call_count, MAX_ATTEMPTS)
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, "failed")
        self.assertNotIn("sensitive", self.job.last_error)
        self.assertEqual(self.job.attempts, MAX_ATTEMPTS)

    def test_recipient_mismatch_inactive_and_unpaid_never_send(self):
        with self.settings(INVOICE_EMAIL_NOT_BEFORE=self.cutoff):
            with patch("accounts.mail_relay.send_invoice") as relay:
                InvoiceEmail.objects.filter(pk=self.job.pk).update(recipient="different@example.test")
                self.assertEqual(send_one_invoice(), "failed")
                self.job.refresh_from_db()
                self.assertEqual(self.job.attempts, MAX_ATTEMPTS)
                # Reset synthetic fixture only; production does not reset terminal records.
                InvoiceEmail.objects.filter(pk=self.job.pk).update(recipient=self.user.email, status="pending", attempts=0)
                self.user.is_active = False
                self.user.save(update_fields=["is_active"])
                self.assertEqual(send_one_invoice(), "failed")
                InvoiceEmail.objects.filter(pk=self.job.pk).update(status="pending", attempts=0)
                self.user.is_active = True
                self.user.save(update_fields=["is_active"])
                self.payment.status = "refunded"
                self.payment.save(update_fields=["status"])
                self.assertEqual(send_one_invoice(), "failed")
                relay.assert_not_called()

@override_settings(PAYMENT_PROVIDER="mock", MAIL_RELAY_ENABLED=True, INVOICE_EMAIL_DELIVERY_ENABLED=True)
class RelayCommittedClaimTests(TransactionTestCase):
    def test_poll_watch_executes_batches_without_real_send(self):
        _, _, payment, _, _ = paid_fixture()
        succeed(payment)
        invoice = Invoice.objects.get()
        with self.settings(INVOICE_EMAIL_NOT_BEFORE=invoice.issued_at - timedelta(seconds=1)):
            with patch("accounts.mail_relay.send_invoice", return_value=True) as relay, patch("orders.management.commands.send_invoice_emails.time.sleep", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    call_command("send_invoice_emails", watch=True, interval=10, stdout=StringIO())
                relay.assert_called_once()

    def test_network_callback_outside_claim_transaction(self):
        _, _, payment, _, _ = paid_fixture()
        succeed(payment)
        invoice = Invoice.objects.get()
        def inspect(delivery, pdf):
            self.assertFalse(connection.in_atomic_block)
            self.assertEqual(InvoiceEmail.objects.get().status, "sending")
            self.assertTrue(pdf.startswith(b"%PDF-"))
            return True
        with self.settings(INVOICE_EMAIL_NOT_BEFORE=invoice.issued_at - timedelta(seconds=1)):
            with patch("accounts.mail_relay.send_invoice", side_effect=inspect) as relay:
                self.assertEqual(send_one_invoice(), "sent")
                relay.assert_called_once()
