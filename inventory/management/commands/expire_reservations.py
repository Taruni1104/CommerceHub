from django.core.management.base import BaseCommand
from inventory.services import expire_stock_reservations


class Command(BaseCommand):
    help = "Release expired reservations and move pending orders to payment failed."

    def handle(self, *args, **options):
        count = expire_stock_reservations()
        self.stdout.write(f"Released {count} expired or related reservations.")
