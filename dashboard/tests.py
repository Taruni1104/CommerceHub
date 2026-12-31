from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework.test import APIClient, APITestCase

from catalog.models import Category, Product
from inventory.models import Inventory
from orders.models import Order
from payments.models import Payment

from .selectors import dashboard_metrics

User = get_user_model()


class DashboardTests(APITestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="dashboardcustomer",
            email="dashboardcustomer@example.com",
            password="StrongPass!123",
        )
        self.admin = User.objects.create_user(
            username="dashboardadmin",
            email="dashboardadmin@example.com",
            password="StrongPass!123",
            role=User.Role.ADMIN,
        )
        category = Category.objects.create(name="Dashboard", slug="dashboard")
        active = Product.objects.create(
            name="Active",
            sku="DASH-A",
            category=category,
            price=Decimal("10"),
        )
        Product.objects.create(
            name="Inactive",
            sku="DASH-I",
            category=category,
            price=Decimal("20"),
            active=False,
        )
        Inventory.objects.create(
            product=active,
            on_hand=1,
            low_stock_threshold=2,
        )
        order = Order.objects.create(
            user=self.customer,
            order_number="DASH-ORDER-1",
            idempotency_key="dash-order-key",
            total=Decimal("10"),
            status=Order.Status.CONFIRMED,
            billing_address_snapshot={},
            shipping_address_snapshot={},
        )
        Payment.objects.create(
            order=order,
            transaction_reference="DASH-TX",
            idempotency_key="dash-payment-key",
            amount=Decimal("10"),
            status=Payment.Status.SUCCEEDED,
        )
        self.client = APIClient()

    def test_dashboard_metrics_use_database_data(self):
        metrics = dashboard_metrics()
        self.assertEqual(metrics["total_customers"], 1)
        self.assertEqual(metrics["active_products"], 1)
        self.assertEqual(metrics["total_orders"], 1)
        self.assertEqual(metrics["revenue"], Decimal("10"))
        self.assertEqual(metrics["pending_orders"], 1)
        self.assertEqual(metrics["cancelled_orders"], 0)
        self.assertEqual(metrics["low_stock_products"], 1)

    def test_dashboard_admin_only(self):
        self.client.force_authenticate(user=self.customer)
        denied = self.client.get("/api/admin/dashboard/")
        self.assertEqual(denied.status_code, 403)
        self.client.force_authenticate(user=self.admin)
        allowed = self.client.get("/api/admin/dashboard/")
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.data["metrics"]["total_orders"], 1)
