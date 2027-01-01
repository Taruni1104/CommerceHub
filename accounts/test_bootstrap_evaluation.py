from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from catalog.models import Product
from inventory.models import Inventory


class EvaluationBootstrapTests(TestCase):
    def test_bootstrap_idempotent_and_does_not_reset_stock_or_password(self):
        User = get_user_model()
        env = {'BOOTSTRAP_ADMIN_EMAIL': 'review@example.test', 'BOOTSTRAP_ADMIN_PASSWORD': 'vVz!1_xar_demo_935', 'BOOTSTRAP_DEMO_CATALOG': 'true'}
        with patch.dict('os.environ', env):
            call_command('bootstrap_evaluation', stdout=StringIO())
        user = User.objects.get(email=env['BOOTSTRAP_ADMIN_EMAIL'])
        self.assertEqual(user.role, User.Role.SUPER_ADMIN)
        self.assertTrue(user.check_password(env['BOOTSTRAP_ADMIN_PASSWORD']))
        inventory = Inventory.objects.get(product__sku='DEMO-001')
        inventory.on_hand = 8
        inventory.save(update_fields=['on_hand'])
        env['BOOTSTRAP_ADMIN_PASSWORD'] = 'different_903!Pass'
        with patch.dict('os.environ', env):
            call_command('bootstrap_evaluation', stdout=StringIO())
        user.refresh_from_db()
        inventory.refresh_from_db()
        self.assertFalse(user.check_password(env['BOOTSTRAP_ADMIN_PASSWORD']))
        self.assertEqual(inventory.on_hand, 8)
        self.assertEqual(Product.objects.filter(sku__startswith='DEMO-').count(), 3)

    def test_existing_customer_not_elevated_and_incomplete_credentials_rejected(self):
        User = get_user_model()
        u = User.objects.create_user(email='customer@example.test', username='customer', password='orig-secret-90#')
        with patch.dict('os.environ', {'BOOTSTRAP_ADMIN_EMAIL': u.email, 'BOOTSTRAP_ADMIN_PASSWORD':'different-secret-90#', 'BOOTSTRAP_DEMO_CATALOG':'false'}):
            call_command('bootstrap_evaluation', stdout=StringIO())
        u.refresh_from_db()
        self.assertFalse(u.is_superuser)
        self.assertTrue(u.check_password('orig-secret-90#'))
        with patch.dict('os.environ', {'BOOTSTRAP_ADMIN_EMAIL': u.email, 'BOOTSTRAP_ADMIN_PASSWORD':'', 'BOOTSTRAP_DEMO_CATALOG':'false'}):
            with self.assertRaises(CommandError):
                call_command('bootstrap_evaluation', stdout=StringIO())
