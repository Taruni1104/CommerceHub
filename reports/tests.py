from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework.test import APIClient, APITestCase

from catalog.models import Category, Product
from orders.models import Order, OrderItem
from payments.models import Payment

from .selectors import (
    best_selling_products,
    daily_sales_report,
    order_status_distribution,
)

User = get_user_model()


class ReportTests(APITestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="reportcustomer",
            email="reportcustomer@example.com",
            password="StrongPass!123",
        )
        self.admin = User.objects.create_user(
            username="reportadmin",
            email="reportadmin@example.com",
            password="StrongPass!123",
            role=User.Role.ADMIN,
        )
        category = Category.objects.create(name="Report", slug="report")
        product = Product.objects.create(
            name="Report Product",
            sku="REPORT-1",
            category=category,
            price=Decimal("10"),
        )
        order = Order.objects.create(
            user=self.customer,
            order_number="REPORT-ORDER-1",
            idempotency_key="report-order-key",
            total=Decimal("20"),
            status=Order.Status.CONFIRMED,
            billing_address_snapshot={},
            shipping_address_snapshot={},
        )
        OrderItem.objects.create(
            order=order,
            product=product,
            product_name_snapshot="Report Product",
            sku_snapshot="REPORT-1",
            unit_price_snapshot=Decimal("10"),
            quantity=2,
            final_total_snapshot=Decimal("20"),
        )
        Payment.objects.create(
            order=order,
            transaction_reference="REPORT-TX",
            idempotency_key="report-payment-key",
            amount=Decimal("20"),
            status=Payment.Status.SUCCEEDED,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)

    def test_database_reports(self):
        daily = list(daily_sales_report())
        self.assertEqual(daily[0]["revenue"], Decimal("20"))
        best = list(best_selling_products())
        self.assertEqual(best[0]["quantity_sold"], 2)
        distribution = list(order_status_distribution())
        self.assertEqual(distribution[0]["status"], Order.Status.CONFIRMED)

    def test_report_api_and_csv_export(self):
        sales = self.client.get("/api/admin/reports/sales/")
        self.assertEqual(sales.status_code, 200)
        customer = self.client.get(
            f"/api/admin/reports/customers/{self.customer.id}/"
        )
        self.assertEqual(customer.status_code, 200)
        self.assertEqual(customer.data[0]["order_number"], "REPORT-ORDER-1")
        csv_response = self.client.get("/api/admin/reports/orders/csv/")
        self.assertEqual(csv_response.status_code, 200)
        self.assertIn("REPORT-ORDER-1", csv_response.content.decode())
