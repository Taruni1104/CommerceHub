"""Optional idempotent demo setup; never changes existing passwords or stock."""
import os
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError
from django.db import transaction

from catalog.models import Category, Product
from inventory.models import Inventory


class Command(BaseCommand):
    help = "Create a private evaluator admin and sample catalogue if explicitly enabled."

    @transaction.atomic
    def handle(self, *args, **options):
        email = os.getenv('BOOTSTRAP_ADMIN_EMAIL', '').strip().lower()
        password = os.getenv('BOOTSTRAP_ADMIN_PASSWORD', '')
        User = get_user_model()
        if bool(email) != bool(password):
            raise CommandError('Set both bootstrap admin variables or neither.')
        if email and not User.objects.filter(email__iexact=email).exists():
            user = User(email=email, username=email, role=User.Role.SUPER_ADMIN,
                        is_staff=True, is_superuser=True)
            try:
                user.full_clean(exclude=['password'])
                validate_password(password, user)
            except ValidationError:
                raise CommandError('Bootstrap admin details did not pass validation.') from None
            user.set_password(password)
            user.save()
            self.stdout.write('Evaluator admin created. Remove bootstrap credentials now.')
        elif email:
            self.stdout.write('Existing account unchanged. No elevation or password reset performed.')
        if os.getenv('BOOTSTRAP_DEMO_CATALOG', '').lower() == 'true':
            category, _ = Category.objects.get_or_create(slug='evaluation-essentials', defaults={'name':'Evaluation essentials'})
            for sku, name, price in [('DEMO-001', 'Canvas tote bag', '299.00'), ('DEMO-002', 'Reusable water bottle', '499.00'), ('DEMO-003', 'Desk notebook', '199.00')]:
                product, created = Product.objects.get_or_create(sku=sku, defaults={'name':name, 'category':category, 'description':'Sample product for assignment evaluation.', 'price':Decimal(price)})
                if created:
                    Inventory.objects.create(product=product, on_hand=15, low_stock_threshold=3)
            self.stdout.write('Sample catalogue ready; existing inventory unchanged.')
