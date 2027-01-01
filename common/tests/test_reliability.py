from django.test import override_settings
import hashlib
import hmac
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import DatabaseError, close_old_connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import UserAddress
from cart.models import Cart, CartItem
from cart.services import CartValidationError
from catalog.models import Category, Product
from coupons.models import Coupon, CouponUsage
from inventory.models import Inventory, InventoryMovement, StockReservation
from inventory.services import expire_stock_reservations
from orders.models import Order
from orders.services import checkout
from payments.models import Payment, PaymentEvent
from payments.services import PaymentError, initiate_payment, process_payment_event


def buyer(name):
    user = get_user_model().objects.create_user(username=name, email=f"{name}@example.test", password="SyntheticPass!123")
    address = UserAddress.objects.create(user=user, line1="Test road", city="Test", state="Test", postal_code="00000", country="Test")
    return user, address


def product_fixture(stock=1):
    category = Category.objects.create(name="Regression", slug="regression")
    product = Product.objects.create(category=category, name="Fixture", sku="REG-1", price=Decimal("10.00"))
    Inventory.objects.create(product=product, on_hand=stock)
    return product


@override_settings(PAYMENT_PROVIDER="mock")
class ReliabilityTests(TestCase):
    def setUp(self):
        self.user, self.address = buyer("regbuyer")
        self.product = product_fixture()
        self.cart = Cart.objects.create(user=self.user)
        CartItem.objects.create(cart=self.cart, product=self.product, quantity=1)

    def order(self):
        return checkout(user=self.user, idempotency_key="reg-checkout", billing_address=self.address, shipping_address=self.address)

    def pay(self, payment, event="reg-event", status="succeeded"):
        return process_payment_event(transaction_reference=payment.transaction_reference, status=status, event_identifier=event, payload={})

    def test_paid_stock_consumed_exactly_once_even_after_expiry(self):
        order = self.order()
        payment = initiate_payment(order=order)
        self.pay(payment)
        self.pay(payment)
        self.pay(payment, event="reg-new-same-outcome")
        self.assertEqual(expire_stock_reservations(now=timezone.now() + timedelta(days=1)), 0)
        inventory = Inventory.objects.get(product=self.product)
        self.assertEqual((inventory.on_hand, inventory.reserved, inventory.available), (0, 0, 0))
        self.assertEqual(order.stock_reservations.get().status, StockReservation.Status.CONSUMED)
        self.assertEqual(InventoryMovement.objects.filter(quantity_change=-1).count(), 1)

    def test_failed_after_success_and_conflicting_replay_rejected(self):
        payment = initiate_payment(order=self.order())
        self.pay(payment)
        with self.assertRaises(PaymentError):
            self.pay(payment, status="failed")
        with self.assertRaises(PaymentError):
            self.pay(payment, event="reg-conflicting-result", status="failed")
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.SUCCEEDED)
        self.assertEqual(PaymentEvent.objects.count(), 1)

    def test_expired_pending_order_rejects_late_payment(self):
        order = self.order()
        payment = initiate_payment(order=order)
        self.assertEqual(expire_stock_reservations(now=timezone.now() + timedelta(days=1)), 1)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAYMENT_FAILED)
        with self.assertRaises(PaymentError):
            self.pay(payment)
        self.assertEqual(Inventory.objects.get(product=self.product).available, 1)

    @override_settings(SIMULATED_WEBHOOK_SECRET="synthetic-test-signing-key")
    def test_unsigned_webhook_rejected_valid_hmac_accepted(self):
        payment = initiate_payment(order=self.order())
        body = json.dumps({"transaction_reference": payment.transaction_reference, "status": "succeeded", "event_identifier": "webhook-reg"}).encode()
        client = APIClient()
        response = client.post("/api/payments/webhook/", body, content_type="application/json")
        self.assertEqual(response.status_code, 403)
        signature = hmac.new(b"synthetic-test-signing-key", body, hashlib.sha256).hexdigest()
        response = client.post("/api/payments/webhook/", body, content_type="application/json", HTTP_X_COMMERCEHUB_SIGNATURE=signature)
        self.assertEqual(response.status_code, 200)

    def test_cart_cleared_and_idempotent_order_survives(self):
        order = self.order()
        self.assertFalse(self.cart.items.exists())
        self.assertEqual(self.order().pk, order.pk)
        self.assertEqual(Order.objects.count(), 1)

    def test_cartless_checkout_returns_client_error(self):
        user, address = buyer("cartless")
        client = APIClient()
        client.force_authenticate(user=user)
        response = client.post("/api/checkout/", {"idempotency_key": "cartless", "billing_address": address.pk, "shipping_address": address.pk}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)

    def test_paid_order_cancel_requires_refund(self):
        order = self.order()
        self.pay(initiate_payment(order=order))
        client = APIClient()
        client.force_authenticate(user=self.user)
        response = client.post(f"/api/orders/{order.pk}/cancel/")
        self.assertEqual(response.status_code, 400)

    def test_database_readiness(self):
        client = APIClient()
        self.assertEqual(client.get("/health/").status_code, 200)
        with patch("config.urls.connection.cursor", side_effect=DatabaseError("synthetic")):
            self.assertEqual(client.get("/health/").status_code, 503)


class CouponConcurrencyTests(TransactionTestCase):
    def test_coupon_limit_concurrent_checkouts(self):
        product = product_fixture(stock=2)
        coupon = Coupon.objects.create(
            code="LIMIT-REG", start_at=timezone.now()-timedelta(days=1),
            expires_at=timezone.now()+timedelta(days=1), usage_limit=1,
            discount_type=Coupon.DiscountType.FIXED, discount_value=Decimal("1"))
        users = [buyer("coupon-a"), buyer("coupon-b")]
        for user, _ in users:
            cart = Cart.objects.create(user=user, coupon=coupon)
            CartItem.objects.create(cart=cart, product=product, quantity=1)
        barrier = Barrier(2)

        def run(index):
            close_old_connections()
            try:
                user, address = users[index]
                barrier.wait(timeout=10)
                checkout(user=user, idempotency_key=f"coupon-reg-{index}", billing_address=address, shipping_address=address)
                return "success"
            except CartValidationError:
                return "limit"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, range(2)))
        self.assertCountEqual(results, ["success", "limit"])
        self.assertEqual(CouponUsage.objects.filter(coupon=coupon).count(), 1)
        self.assertEqual(Inventory.objects.get(product=product).reserved, 1)


class AdminManagementTests(TestCase):
    def setUp(self):
        self.customer, _ = buyer("manage-customer")
        self.admin, _ = buyer("manage-admin")
        self.admin.role = "admin"
        self.admin.save(update_fields=["role"])
        self.client = APIClient()

    def test_admin_customer_isolation_and_deactivation(self):
        self.client.force_authenticate(user=self.customer)
        self.assertEqual(self.client.get("/api/admin/customers/").status_code, 403)
        self.client.force_authenticate(user=self.admin)
        response = self.client.get("/api/admin/customers/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        response = self.client.patch(f"/api/admin/customers/{self.customer.pk}/", {"is_active": False, "role":"super_admin"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_active)
        self.assertEqual(self.customer.role, "customer")
        response = self.client.patch(f"/api/admin/customers/{self.admin.pk}/", {"is_active": False}, format="json")
        self.assertEqual(response.status_code, 404)

    def test_coupon_admin_crud_and_validation(self):
        data = {"code": "REG-ADMIN", "start_at": (timezone.now()-timedelta(days=1)).isoformat(),
                "expires_at": (timezone.now()+timedelta(days=1)).isoformat(), "discount_type": "percentage",
                "discount_value": "101.00", "minimum_order_value": "0"}
        self.client.force_authenticate(user=self.customer)
        self.assertEqual(self.client.get("/api/admin/coupons/").status_code, 403)
        self.client.force_authenticate(user=self.admin)
        self.assertEqual(self.client.post("/api/admin/coupons/", data, format="json").status_code, 400)
        data["discount_value"] = "10"
        response = self.client.post("/api/admin/coupons/", data, format="json")
        self.assertEqual(response.status_code, 201)
        coupon_id = response.data["id"]
        response = self.client.patch(f"/api/admin/coupons/{coupon_id}/", {"active": False}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Coupon.objects.get(pk=coupon_id).active)


class AuthenticationSecurityTests(TestCase):
    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", EMAIL_PUBLIC_ORIGIN="https://commerce.example.test")
    def test_password_reset_email_contains_usable_token(self):
        from django.core import mail
        from urllib.parse import urlparse, parse_qs
        user, _ = buyer("reset-reg")
        client = APIClient()
        self.assertEqual(client.post("/api/auth/password/reset/", {"email": user.email}, format="json").status_code, 200)
        link = next(line for line in mail.outbox[0].body.splitlines() if "uid=" in line)
        query = parse_qs(urlparse(link).fragment)
        response = client.post("/api/auth/password/reset/confirm/", {"uid": query["uid"][0], "token": query["token"][0], "new_password": "BrandNewSyntheticPass!456"}, format="json")
        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.check_password("BrandNewSyntheticPass!456"))

    def test_login_enforces_csrf_when_browser_requests(self):
        user, _ = buyer("csrf-reg")
        client = APIClient(enforce_csrf_checks=True)
        data = {"email": user.email, "password": "SyntheticPass!123"}
        self.assertEqual(client.post("/api/auth/login/", data, format="json").status_code, 403)
        self.assertEqual(client.get("/").status_code, 200)
        token = client.cookies["csrftoken"].value
        self.assertEqual(client.post("/api/auth/login/", data, format="json", HTTP_X_CSRFTOKEN=token).status_code, 200)


class AdditionalReliabilityTests(TestCase):
    def test_max_length_checkout_key_and_reservation_key_fit(self):
        product = product_fixture()
        user, address = buyer("long-key")
        cart = Cart.objects.create(user=user)
        CartItem.objects.create(cart=cart, product=product, quantity=1)
        order = checkout(user=user, idempotency_key="x"*100, billing_address=address, shipping_address=address)
        self.assertEqual(len(order.stock_reservations.get().reservation_key), 64)

    def test_entrypoints_and_admin_denial(self):
        client = APIClient()
        for url in ("/", "/admin-ui/", "/health/", "/api/schema/", "/api/docs/", "/api/products/"):
            self.assertEqual(client.get(url).status_code, 200, url)
        self.assertEqual(client.get("/admin/").status_code, 302)
        self.assertEqual(client.get("/api/admin/dashboard/").status_code, 403)


class AddressRenderingTests(TestCase):
    def test_address_api_preserves_text_and_template_escapes_line_one(self):
        user, _ = buyer("address-rendering")
        client = APIClient()
        client.force_authenticate(user=user)
        literal = "Synthetic <b>address</b>"
        created = client.post("/api/auth/addresses/", {
            "line1": literal, "city": "Test", "state": "Test",
            "postal_code": "00000", "country": "Test",
        }, format="json")
        self.assertEqual(created.status_code, 201)
        listing = client.get("/api/auth/addresses/")
        self.assertIn(literal, [item["line1"] for item in listing.data["results"]])
        # The REST field stays plain data; the HTML boundary must encode it.
        html = client.get("/").content.decode()
        self.assertIn("${escapeHtml(a.line1)}", html)
        self.assertNotIn("${a.line1}", html)
