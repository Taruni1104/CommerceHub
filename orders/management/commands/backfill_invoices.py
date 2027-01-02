from django.core.management.base import BaseCommand
from orders.invoices import issue_invoice
from orders.models import Invoice
from payments.models import Payment


class Command(BaseCommand):
    help = "Create downloadable historical paid-order receipts. Never sends or queues old invoices."

    def handle(self, *args, **options):
        count = 0
        payments = Payment.objects.filter(status__in=[Payment.Status.SUCCEEDED, Payment.Status.REFUNDED],
                                          order__invoice__isnull=True).select_related("order")
        for payment in payments.iterator():
            if issue_invoice(payment.order, payment, queue_email=False):
                count += 1
        self.stdout.write(f"Receipts backfilled: {count}; emails queued: 0.")
