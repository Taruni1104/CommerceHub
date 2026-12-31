from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient, APITestCase

from accounts.models import UserAddress
from cart.models import Cart, CartItem
from catalog.models import Category, Product
from inventory.models import Inventory, StockReservation

from .models import Order, OrderItem
from .services import CheckoutError, cancel_order, change_order_status, checkout

User = get_user_model()


class CheckoutTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="checkoutuser",
            email="checkout@example.com",
            password="StrongPass!123",
        )
        self.billing = UserAddress.objects.create(
            user=self.user,
            line1="1 Billing",
            city="Billing City",
            state="State",
            postal_code="10001",
            country="Country",
        )
        self.shipping = UserAddress.objects.create(
            user=self.user,
            line1="2 Shipping",
            city="Shipping City",
            state="State",
            postal_code="20002",
            country="Country",
        )
        category = Category.objects.create(name="Checkout", slug="checkout")
        self.product = Product.objects.create(
            name="Checkout Product",
            sku="CHECKOUT-1",
            category=category,
            price=Decimal("10.00"),
        )
        Inventory.objects.create(product=self.product, on_hand=5)
        cart = Cart.objects.create(user=self.user)
        CartItem.objects.create(cart=cart, product=self.product, quantity=2)

    def test_checkout_creates_snapshot_reservation_and_address(self):
        order = checkout(
            user=self.user,
            idempotency_key="checkout-key-1",
            billing_address=self.billing,
            shipping_address=self.shipping,
        )
        item = order.items.get()
        self.assertEqual(item.product_name_snapshot, "Checkout Product")
        self.assertEqual(item.unit_price_snapshot, Decimal("10.00"))
        self.assertEqual(item.final_total_snapshot, Decimal("20.00"))
        self.assertEqual(order.billing_address_snapshot["line1"], "1 Billing")
        self.assertEqual(order.shipping_address_snapshot["line1"], "2 Shipping")
        self.assertEqual(order.status_history.count(), 1)
        self.assertEqual(order.stock_reservations.get().quantity, 2)
        self.assertEqual(order.stock_reservations.get().status, "active")

    def test_duplicate_checkout_returns_existing_order(self):
        first = checkout(
            user=self.user,
            idempotency_key="duplicate-key",
            billing_address=self.billing,
            shipping_address=self.shipping,
        )
        second = checkout(
            user=self.user,
            idempotency_key="duplicate-key",
            billing_address=self.billing,
            shipping_address=self.shipping,
        )
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Order.objects.filter(idempotency_key="duplicate-key").count(), 1)

    def test_product_price_change_does_not_change_order_snapshot(self):
        order = checkout(
            user=self.user,
            idempotency_key="price-key",
            billing_address=self.billing,
            shipping_address=self.shipping,
        )
        self.product.price = Decimal("99.00")
        self.product.save(update_fields=["price"])
        order.refresh_from_db()
        item = order.items.get()
        self.assertEqual(item.unit_price_snapshot, Decimal("10.00"))
        self.assertEqual(item.final_total_snapshot, Decimal("20.00"))

    def test_invalid_transition_and_customer_cancel_after_dispatch(self):
        order = checkout(
            user=self.user,
            idempotency_key="transition-key",
            billing_address=self.billing,
            shipping_address=self.shipping,
        )
        with self.assertRaises(CheckoutError):
            change_order_status(
                order=order,
                to_status=Order.Status.SHIPPED,
                actor=self.user,
                reason="Invalid",
            )
        change_order_status(
            order=order,
            to_status=Order.Status.CONFIRMED,
            actor=self.user,
            reason="Confirmed",
        )
        change_order_status(
            order=order,
            to_status=Order.Status.PROCESSING,
            actor=self.user,
            reason="Processing",
        )
        change_order_status(
            order=order,
            to_status=Order.Status.SHIPPED,
            actor=self.user,
            reason="Shipped",
        )
        with self.assertRaises(CheckoutError):
            cancel_order(order=order, actor=self.user)

    def test_partial_order_failure_rolls_back_reservation_and_order(self):
        with patch(
            "orders.services.OrderItem.objects.create",
            side_effect=Exception("forced order item failure"),
        ):
            with self.assertRaises(Exception):
                checkout(
                    user=self.user,
                    idempotency_key="rollback-key",
                    billing_address=self.billing,
                    shipping_address=self.shipping,
                )
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(StockReservation.objects.count(), 0)
        inventory = Inventory.objects.get(product=self.product)
        self.assertEqual(inventory.reserved, 0)


class CheckoutAPITests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="checkoutapi",
            email="checkoutapi@example.com",
            password="StrongPass!123",
        )
        self.address = UserAddress.objects.create(
            user=self.user,
            line1="1 API Address",
            city="City",
            state="State",
            postal_code="12345",
            country="Country",
        )
        category = Category.objects.create(name="API Checkout", slug="api-checkout")
        product = Product.objects.create(
            name="API Checkout Product",
            sku="API-CHECKOUT-1",
            category=category,
            price=Decimal("5.00"),
        )
        Inventory.objects.create(product=product, on_hand=2)
        cart = Cart.objects.create(user=self.user)
        CartItem.objects.create(cart=cart, product=product, quantity=1)
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_checkout_api_and_customer_order_isolation(self):
        response = self.client.post(
            "/api/checkout/",
            {
                "idempotency_key": "api-checkout-key",
                "billing_address": self.address.id,
                "shipping_address": self.address.id,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        order_id = response.data["id"]
        detail = self.client.get(f"/api/orders/{order_id}/")
        self.assertEqual(detail.status_code, 200)
        other = User.objects.create_user(
            username="othercheckout",
            email="othercheckout@example.com",
            password="StrongPass!123",
        )
        self.client.force_authenticate(user=other)
        forbidden = self.client.get(f"/api/orders/{order_id}/")
        self.assertEqual(forbidden.status_code, 404)
