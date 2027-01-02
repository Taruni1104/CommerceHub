from django.core.management.base import BaseCommand, CommandError
from orders.invoices import reconcile_relay_invoice


class Command(BaseCommand):
    help = "Record an externally verified outcome for an ambiguous relay send. Does not send any email."

    def add_arguments(self, parser):
        parser.add_argument("--invoice", required=True)
        parser.add_argument("--outcome", required=True, choices=["accepted", "not-accepted"])
        parser.add_argument("--confirm-provider-evidence", action="store_true")

    def handle(self, *args, **options):
        if not options["confirm_provider_evidence"]:
            raise CommandError("Verify the relay/provider outcome before recording reconciliation.")
        try:
            result = reconcile_relay_invoice(options["invoice"], options["outcome"])
        except ValueError as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(f"Verified outcome recorded: {result}. No email transmitted.")
