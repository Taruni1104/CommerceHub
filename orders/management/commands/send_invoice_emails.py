from django.core.management.base import BaseCommand
from django.conf import settings
from orders.invoices import retry_stale_invoice_emails, send_one_invoice


class Command(BaseCommand):
    help = "Deliver queued invoice PDFs using the configured transactional mail provider."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=20)
        parser.add_argument("--retry-stale", action="store_true",
                            help="Explicitly retry interrupted sends older than 30 minutes (possible duplicate).")

    def handle(self, *args, **options):
        if not settings.INVOICE_EMAIL_DELIVERY_ENABLED:
            self.stdout.write("Invoice email delivery is disabled; all queued invoices retained.")
            return
        if options["retry_stale"]:
            count = retry_stale_invoice_emails()
            self.stdout.write(f"Operator requested retry of {count} interrupted sends.")
        sent = failed = 0
        for _ in range(min(100, max(0, options["limit"]))):
            result = send_one_invoice()
            if result in {"empty", "disabled"}:
                break
            sent += result == "sent"
            failed += result == "failed"
        self.stdout.write(f"Provider accepted: {sent}; failed: {failed}.")
