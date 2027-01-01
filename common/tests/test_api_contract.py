from django.test import override_settings
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from accounts.models import UserAddress
from catalog.models import Category, Product
from coupons.models import Coupon
from inventory.models import Inventory
from orders.models import Order
from payments.models import Payment

User = get_user_model()


@override_settings(PAYMENT_PROVIDER="mock")
class CriticalApiContractTests(APITestCase):
    def setUp(self):
        self.client = APIClient()
        self.category = Category.objects.create(name="Contract", slug="contract")
        self.product = Product.objects.create(
            name="Contract Product",
            sku="CONTRACT-1",
            category=self.category,
            price=Decimal("10.00"),
        )
        Inventory.objects.create(product=self.product, on_hand=5)
        self.customer = User.objects.create_user(
            username="contractcustomer",
            email="contractcustomer@example.com",
            password="StrongPass!123",
        )
        self.address = UserAddress.objects.create(
            user=self.customer,
            line1="1 Contract",
            city="Contract City",
            state="State",
            postal_code="12345",
            country="Country",
        )
        self.admin = User.objects.create_user(
            username="contractadmin",
            email="contractadmin@example.com",
            password="StrongPass!123",
            role=User.Role.ADMIN,
        )

    def test_customer_registration_login_profile_address_contract(self):
        register = self.client.post(
            "/api/auth/register/",
            {
                "email": "contract-new@example.com",
                "username": "contractnew",
                "password": "StrongPass!123",
            },
            format="json",
        )
        self.assertEqual(register.status_code, 201)
        login = self.client.post(
            "/api/auth/login/",
            {"email": "contract-new@example.com", "password": "StrongPass!123"},
            format="json",
        )
        self.assertEqual(login.status_code, 200)
        profile = self.client.get("/api/auth/profile/")
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.data["email"], "contract-new@example.com")
        address = self.client.post(
            "/api/auth/addresses/",
            {
                "line1": "2 Contract",
                "city": "City",
                "state": "State",
                "postal_code": "54321",
                "country": "Country",
            },
            format="json",
        )
        self.assertEqual(address.status_code, 201)
        self.assertEqual(address.data["line1"], "2 Contract")

    def test_customer_coupon_checkout_payment_success_history_contract(self):
        self.client.force_authenticate(user=self.customer)
        coupon = Coupon.objects.create(
            code="CONTRACT10",
            start_at=timezone.now() - timedelta(days=1),
            expires_at=timezone.now() + timedelta(days=1),
            minimum_order_value=Decimal("5"),
            discount_type=Coupon.DiscountType.PERCENTAGE,
            discount_value=Decimal("10"),
        )
        add = self.client.post(
            "/api/cart/items/",
            {"product": self.product.id, "quantity": 2},
            format="json",
        )
        self.assertEqual(add.status_code, 201)
        apply = self.client.post(
            "/api/cart/coupon/",
            {"code": coupon.code},
            format="json",
        )
        self.assertEqual(apply.status_code, 200)
        checkout = self.client.post(
            "/api/checkout/",
            {
                "idempotency_key": "contract-checkout",
                "billing_address": self.address.id,
                "shipping_address": self.address.id,
            },
            format="json",
        )
        self.assertEqual(checkout.status_code, 201)
        order_id = checkout.data["id"]
        payment = self.client.post(
            "/api/payments/simulate/",
            {
                "order": order_id,
                "status": "succeeded",
                "event_identifier": "contract-success",
            },
            format="json",
        )
        self.assertEqual(payment.status_code, 200)
        self.assertEqual(payment.data["payment"]["status"], "succeeded")
        history = self.client.get("/api/orders/")
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.data["results"][0]["id"], order_id)
        detail = self.client.get(f"/api/orders/{order_id}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["status"], "confirmed")

    def test_payment_failure_releases_stock_contract(self):
        self.client.force_authenticate(user=self.customer)
        self.client.post(
            "/api/cart/items/",
            {"product": self.product.id, "quantity": 1},
            format="json",
        )
        checkout = self.client.post(
            "/api/checkout/",
            {
                "idempotency_key": "contract-failure",
                "billing_address": self.address.id,
                "shipping_address": self.address.id,
            },
            format="json",
        )
        self.assertEqual(checkout.status_code, 201)
        failed = self.client.post(
            "/api/payments/simulate/",
            {
                "order": checkout.data["id"],
                "status": "failed",
                "event_identifier": "contract-failed",
            },
            format="json",
        )
        self.assertEqual(failed.status_code, 200)
        inventory = Inventory.objects.get(product=self.product)
        self.assertEqual(inventory.reserved, 0)
        self.assertEqual(inventory.available, 5)

    def test_admin_create_product_adjust_inventory_dashboard_report_csv_contract(self):
        self.client.force_authenticate(user=self.admin)
        product = self.client.post(
            "/api/products/",
            {
                "name": "Admin Contract",
                "sku": "ADMIN-CONTRACT-1",
                "category": self.category.id,
                "price": "25.00",
                "active": True,
            },
            format="json",
        )
        self.assertEqual(product.status_code, 201)
        adjust = self.client.post(
            "/api/admin/inventory/adjust/",
            {
                "product": product.data["id"],
                "quantity_change": 3,
                "reason": "Contract delivery",
            },
            format="json",
        )
        self.assertEqual(adjust.status_code, 200)
        inventory = self.client.get("/api/admin/inventory/")
        self.assertEqual(inventory.status_code, 200)
        self.assertEqual(inventory.data["results"][1]["on_hand"], 3)
        dashboard = self.client.get("/api/admin/dashboard/")
        self.assertEqual(dashboard.status_code, 200)
        report = self.client.get("/api/admin/reports/sales/")
        self.assertEqual(report.status_code, 200)
        csv_response = self.client.get("/api/admin/reports/orders/csv/")
        self.assertEqual(csv_response.status_code, 200)
        self.assertEqual(csv_response["Content-Type"], "text/csv")

    def test_customer_cannot_access_admin_and_other_customer_payment(self):
        self.client.force_authenticate(user=self.customer)
        denied = self.client.get("/api/admin/dashboard/")
        self.assertEqual(denied.status_code, 403)
        order = Order.objects.create(
            user=self.customer,
            order_number="CONTRACT-OTHER",
            idempotency_key="contract-other",
            total=Decimal("10"),
            billing_address_snapshot={},
            shipping_address_snapshot={},
        )
        payment = Payment.objects.create(
            order=order,
            transaction_reference="CONTRACT-TX",
            idempotency_key="contract-payment",
            amount=Decimal("10"),
        )
        other = User.objects.create_user(
            username="contractother",
            email="contractother@example.com",
            password="StrongPass!123",
        )
        self.client.force_authenticate(user=other)
        forbidden = self.client.get(f"/api/payments/{payment.id}/")
        self.assertEqual(forbidden.status_code, 404)
