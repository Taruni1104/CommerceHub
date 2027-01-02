from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from cart.models import Cart
from catalog.models import Category, Product
from inventory.models import Inventory
from orders.models import Order
from payments.models import Payment


@override_settings(PAYMENT_PROVIDER="mock")
class RoleBoundaryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.customer = User.objects.create_user(email="customer-role@example.test", username="rolecustomer", password="Synthetic-Customer-876!", role=User.Role.CUSTOMER)
        cls.admin = User.objects.create_user(email="admin-role@example.test", username="roleadmin", password="Synthetic-Admin-876!", role=User.Role.ADMIN, is_staff=False)
        cls.superadmin = User.objects.create_superuser(email="super-role@example.test", username="rolesuper", password="Synthetic-Super-876!", role=User.Role.SUPER_ADMIN)
        cls.category = Category.objects.create(name="Test", slug="test")
        cls.product = Product.objects.create(name="Test product", sku="ROLE-1", category=cls.category, price="100")
        Inventory.objects.create(product=cls.product, on_hand=5)

    def authenticate(self, user):
        self.client = APIClient()
        self.client.force_authenticate(user=user)

    def test_admin_and_super_admin_cannot_shop_or_initiate_customer_payment(self):
        for user in (self.admin, self.superadmin):
            self.authenticate(user)
            operations = [
                ("get", "/api/auth/addresses/", {}),
                ("post", "/api/auth/addresses/", {}),
                ("patch", "/api/auth/addresses/1/", {}),
                ("delete", "/api/auth/addresses/1/", {}),
                ("get", "/api/cart/", {}),
                ("post", "/api/cart/items/", {"product": self.product.pk, "quantity": 1}),
                ("patch", "/api/cart/items/1/", {"quantity": 2}),
                ("delete", "/api/cart/items/1/", {}),
                ("post", "/api/cart/coupon/", {"code": "NO"}),
                ("delete", "/api/cart/coupon/", {}),
                ("post", "/api/checkout/", {"idempotency_key": "admin-checkout", "billing_address": 1, "shipping_address": 1}),
                ("post", "/api/orders/1/cancel/", {}),
                ("post", "/api/payments/initiate/", {"order": 1}),
                ("post", "/api/payments/simulate/", {"order": 1, "status": "succeeded", "event_identifier": "wrong-role"}),
                ("post", "/api/payments/razorpay/verify/", {"order": 1}),
            ]
            for method, url, payload in operations:
                with self.subTest(role=user.role, method=method, url=url):
                    response = getattr(self.client, method)(url, payload, format="json")
                    self.assertEqual(response.status_code, 403)
        self.assertFalse(Cart.objects.exists())
        self.assertFalse(Order.objects.exists())
        self.assertFalse(Payment.objects.exists())

    def test_customer_cannot_manage_operations_but_can_shop(self):
        self.authenticate(self.customer)
        self.assertEqual(self.client.get("/api/cart/").status_code, 200)
        self.assertEqual(self.client.post("/api/cart/items/", {"product": self.product.pk, "quantity": 1}, format="json").status_code, 201)
        for url in ("/api/admin/dashboard/", "/api/admin/customers/", "/api/admin/administrators/", "/api/admin/coupons/", "/api/admin/inventory/", "/api/admin/reports/sales/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.post("/api/products/", {}, format="json").status_code, 403)
        self.assertEqual(self.client.post("/api/orders/1/status/", {}, format="json").status_code, 403)
        self.assertEqual(self.client.post("/api/payments/1/refund/", {}, format="json").status_code, 403)

    def test_admin_and_super_admin_can_access_operations_read_endpoints(self):
        for user in (self.admin, self.superadmin):
            self.authenticate(user)
            for url in ("/api/admin/dashboard/", "/api/admin/customers/", "/api/admin/coupons/", "/api/admin/inventory/", "/api/admin/reports/sales/", "/api/orders/", "/api/payments/"):
                self.assertEqual(self.client.get(url).status_code, 200, (user.role, url))

    def test_only_super_admin_may_manage_ordinary_administrators(self):
        endpoint = "/api/admin/administrators/"
        payload = {"email": "additional@example.test", "username": "additionaladmin", "password": "Synthetic-New-Admin-876!"}
        for user in (self.customer, self.admin):
            self.authenticate(user)
            self.assertEqual(self.client.get(endpoint).status_code, 403)
            self.assertEqual(self.client.post(endpoint, payload, format="json").status_code, 403)
            self.assertEqual(self.client.patch(endpoint + str(self.admin.pk) + "/", {"is_active": False}, format="json").status_code, 403)

        self.authenticate(self.superadmin)
        response = self.client.get(endpoint)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([record["id"] for record in response.data["results"]], [self.admin.pk])
        self.assertEqual(self.client.post(endpoint, {**payload, "role": "super_admin"}, format="json").status_code, 400)
        response = self.client.post(endpoint, payload, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertNotIn("password", response.data)
        new_admin = get_user_model().objects.get(pk=response.data["id"])
        self.assertEqual(new_admin.role, "admin")
        self.assertFalse(new_admin.is_staff)
        self.assertFalse(new_admin.is_superuser)
        self.assertTrue(new_admin.check_password(payload["password"]))
        url = endpoint + str(new_admin.pk) + "/"
        self.assertEqual(self.client.patch(url, {"role": "super_admin"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(url, {"is_active": False}, format="json").status_code, 200)
        new_admin.refresh_from_db()
        self.assertFalse(new_admin.is_active)
        self.assertEqual(self.client.patch(endpoint + str(self.superadmin.pk) + "/", {"is_active": False}, format="json").status_code, 404)
        self.assertEqual(self.client.patch(endpoint + str(self.customer.pk) + "/", {"is_active": False}, format="json").status_code, 404)
        self.authenticate(new_admin)
        self.assertEqual(self.client.get("/api/admin/dashboard/").status_code, 403)

    def test_native_django_maintenance_console_is_super_admin_only(self):
        self.admin.is_staff = True
        self.admin.save(update_fields=["is_staff"])
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get("/admin/").status_code, 302)
        self.client.force_login(self.superadmin)
        self.assertEqual(self.client.get("/admin/").status_code, 200)
