from decimal import Decimal
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from catalog.models import Category, Product
from coupons.models import Coupon, CouponUsage
from inventory.models import Inventory
from orders.models import Order

from .models import Cart, CartItem
from .services import CartValidationError, calculate_cart

User = get_user_model()


class CartCalculationTests(TestCase):
    def setUp(self):
        category = Category.objects.create(name="Cart", slug="cart")
        self.product = Product.objects.create(
            name="Cart Product",
            sku="CART-1",
            category=category,
            price=Decimal("10.00"),
        )
        Inventory.objects.create(product=self.product, on_hand=5)
        self.user = User.objects.create_user(
            username="cartuser",
            email="cart@example.com",
            password="StrongPass!123",
        )
        self.cart = Cart.objects.create(user=self.user)
        CartItem.objects.create(cart=self.cart, product=self.product, quantity=2)

    def test_server_calculates_subtotal_discount_and_total(self):
        coupon = Coupon.objects.create(
            code="PERCENT10",
            start_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=1),
            minimum_order_value=Decimal("15.00"),
            discount_type=Coupon.DiscountType.PERCENTAGE,
            discount_value=Decimal("10"),
        )
        self.cart.coupon = coupon
        self.cart.save(update_fields=["coupon"])
        calculation = calculate_cart(self.cart)
        self.assertEqual(calculation["subtotal"], Decimal("20.00"))
        self.assertEqual(calculation["discount"], Decimal("2.00"))
        self.assertEqual(calculation["total"], Decimal("18.00"))

    def test_cart_rejects_quantity_over_available_stock(self):
        self.cart.items.update(quantity=6)
        with self.assertRaises(CartValidationError):
            calculate_cart(self.cart)


class CartAPITests(APITestCase):
    def setUp(self):
        category = Category.objects.create(name="API Cart", slug="api-cart")
        self.product = Product.objects.create(
            name="API Cart Product",
            sku="API-CART-1",
            category=category,
            price=Decimal("12.50"),
        )
        Inventory.objects.create(product=self.product, on_hand=3)
        self.user = User.objects.create_user(
            username="apicart",
            email="apicart@example.com",
            password="StrongPass!123",
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_add_update_delete_cart_item(self):
        add_response = self.client.post(
            "/api/cart/items/",
            {"product": self.product.id, "quantity": 2},
            format="json",
        )
        self.assertEqual(add_response.status_code, 201)
        item = CartItem.objects.get(cart__user=self.user)
        patch_response = self.client.patch(
            f"/api/cart/items/{item.id}/",
            {"quantity": 3},
            format="json",
        )
        self.assertEqual(patch_response.status_code, 200)
        item.refresh_from_db()
        self.assertEqual(item.quantity, 3)
        delete_response = self.client.delete(f"/api/cart/items/{item.id}/")
        self.assertEqual(delete_response.status_code, 204)

    def test_cart_view_uses_server_price_and_calculation(self):
        self.client.post(
            "/api/cart/items/",
            {"product": self.product.id, "quantity": 2},
            format="json",
        )
        response = self.client.get("/api/cart/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["subtotal"], Decimal("25.00"))
        self.assertEqual(response.data["total"], Decimal("25.00"))

    def test_coupon_apply_expiry_and_minimum_order(self):
        coupon = Coupon.objects.create(
            code="FIXED5",
            start_at=timezone.now() - timedelta(days=1),
            expires_at=timezone.now() + timedelta(days=1),
            minimum_order_value=Decimal("50.00"),
            discount_type=Coupon.DiscountType.FIXED,
            discount_value=Decimal("5"),
        )
        self.client.post(
            "/api/cart/items/",
            {"product": self.product.id, "quantity": 2},
            format="json",
        )
        response = self.client.post(
            "/api/cart/coupon/",
            {"code": "FIXED5"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Minimum order value", response.data["detail"])

    def test_expired_coupon_is_rejected(self):
        Coupon.objects.create(
            code="EXPIRED",
            start_at=timezone.now() - timedelta(days=2),
            expires_at=timezone.now() - timedelta(days=1),
            discount_type=Coupon.DiscountType.FIXED,
            discount_value=Decimal("5"),
        )
        response = self.client.post(
            "/api/cart/coupon/",
            {"code": "EXPIRED"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("expired", response.data["detail"].lower())

    def test_coupon_usage_limit_is_rejected(self):
        coupon = Coupon.objects.create(
            code="LIMIT1",
            start_at=timezone.now() - timedelta(days=1),
            expires_at=timezone.now() + timedelta(days=1),
            usage_limit=1,
            discount_type=Coupon.DiscountType.FIXED,
            discount_value=Decimal("5"),
        )
        order = Order.objects.create(
            user=self.user,
            order_number="LIMIT-ORDER-1",
            idempotency_key="limit-order-key",
            total=Decimal("10.00"),
            billing_address_snapshot={},
            shipping_address_snapshot={},
        )
        CouponUsage.objects.create(coupon=coupon, user=self.user, order=order)
        response = self.client.post(
            "/api/cart/coupon/",
            {"code": "LIMIT1"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("usage limit", response.data["detail"].lower())
