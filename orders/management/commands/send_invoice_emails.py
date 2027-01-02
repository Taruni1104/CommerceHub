import time
from django.core.management.base import BaseCommand, CommandError
from django.conf import settings
from django.db import close_old_connections
from orders.invoices import retry_stale_invoice_emails, send_one_invoice, relay_cutoff


class Command(BaseCommand):
    help = "Deliver queued invoice PDFs via the configured transactional mail provider."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=20)
        parser.add_argument("--watch", action="store_true",
                            help="Poll continuously in a lightweight service-local worker.")
        parser.add_argument("--interval", type=int, default=30)
        parser.add_argument("--retry-stale", action="store_true",
                            help="Explicitly retry interrupted LEGACY sends after 30 minutes (possible duplicate). Never relay.")

    def handle(self, *args, **options):
        if not settings.INVOICE_EMAIL_DELIVERY_ENABLED:
            self.stdout.write("Invoice email delivery is disabled; all queued invoices retained.")
            return
        if getattr(settings, "MAIL_RELAY_ENABLED", False):
            if relay_cutoff() is None:
                raise CommandError("Relay mode requires an explicit timezone-aware INVOICE_EMAIL_NOT_BEFORE cutoff.")
            if options["retry_stale"]:
                raise CommandError("Interrupted relay sends require manual reconciliation; stale retry is forbidden.")
        if options["retry_stale"]:
            count = retry_stale_invoice_emails()
            self.stdout.write(f"Operator requested retry of {count} interrupted legacy sends.")
        limit = min(100, max(1, options["limit"]))
        interval = min(300, max(10, options["interval"]))
        while True:
            sent = failed = ambiguous = 0
            try:
                close_old_connections()
                for _ in range(limit):
                    result = send_one_invoice()
                    if result == "relay-unconfigured":
                        raise CommandError("Relay mode requires an explicit timezone-aware cutoff.")
                    if result in {"empty", "disabled"}:
                        break
                    sent += result == "sent"
                    failed += result == "failed"
                    ambiguous += result == "ambiguous"
                if sent or failed or ambiguous or not options["watch"]:
                    self.stdout.write(f"Provider accepted: {sent}; failed: {failed}; held for reconciliation: {ambiguous}.")
            except CommandError:
                raise
            except Exception:
                # A partially completed claim remains SENDING. Never include sensitive data in logs.
                if not options["watch"]:
                    raise CommandError("Invoice worker failed; any claimed delivery retained for review.") from None
                self.stderr.write("Invoice worker temporarily unavailable; retrying poll.")
            finally:
                close_old_connections()
            if not options["watch"]:
                return
            time.sleep(interval)
