from django.test import override_settings
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from accounts.models import UserAddress
from cart.models import Cart, CartItem
from catalog.models import Category, Product
from inventory.models import Inventory, StockReservation
from orders.models import Order
from orders.services import change_order_status, checkout

from .models import Payment, PaymentEvent, Refund
from .services import initiate_payment, process_payment_event, refund_payment

User = get_user_model()


@override_settings(PAYMENT_PROVIDER="mock")
class PaymentTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="paymentuser",
            email="payment@example.com",
            password="StrongPass!123",
        )
        self.address = UserAddress.objects.create(
            user=self.user,
            line1="1 Payment",
            city="City",
            state="State",
            postal_code="12345",
            country="Country",
        )
        category = Category.objects.create(name="Payment", slug="payment")
        product = Product.objects.create(
            name="Payment Product",
            sku="PAYMENT-1",
            category=category,
            price=Decimal("10.00"),
        )
        Inventory.objects.create(product=product, on_hand=2)
        cart = Cart.objects.create(user=self.user)
        CartItem.objects.create(cart=cart, product=product, quantity=1)
        self.order = checkout(
            user=self.user,
            idempotency_key="payment-order-key",
            billing_address=self.address,
            shipping_address=self.address,
        )

    def test_duplicate_payment_initiation_returns_existing_payment(self):
        first = initiate_payment(order=self.order)
        second = initiate_payment(order=self.order)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Payment.objects.filter(order=self.order).count(), 1)

    def test_repeated_success_event_is_processed_once(self):
        payment = initiate_payment(order=self.order)
        first = process_payment_event(
            transaction_reference=payment.transaction_reference,
            status="succeeded",
            event_identifier="success-event",
            payload={"status": "succeeded"},
        )
        second = process_payment_event(
            transaction_reference=payment.transaction_reference,
            status="succeeded",
            event_identifier="success-event",
            payload={"status": "succeeded"},
        )
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(PaymentEvent.objects.filter(event_identifier="success-event").count(), 1)
        payment.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.SUCCEEDED)
        self.assertEqual(self.order.status, Order.Status.CONFIRMED)

    def test_failed_payment_releases_reservation_once(self):
        payment = initiate_payment(order=self.order)
        process_payment_event(
            transaction_reference=payment.transaction_reference,
            status="failed",
            event_identifier="failed-event",
            payload={"status": "failed"},
        )
        process_payment_event(
            transaction_reference=payment.transaction_reference,
            status="failed",
            event_identifier="failed-event",
            payload={"status": "failed"},
        )
        payment.refresh_from_db()
        self.order.refresh_from_db()
        reservation = StockReservation.objects.get(order=self.order)
        inventory = reservation.product.inventory
        inventory.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.FAILED)
        self.assertEqual(self.order.status, Order.Status.PAYMENT_FAILED)
        self.assertEqual(reservation.status, StockReservation.Status.RELEASED)
        self.assertEqual(inventory.reserved, 0)
        self.assertEqual(inventory.available, 2)

    def test_refund_is_idempotent_and_updates_order(self):
        payment = initiate_payment(order=self.order)
        process_payment_event(
            transaction_reference=payment.transaction_reference,
            status="succeeded",
            event_identifier="refund-success-event",
            payload={"status": "succeeded"},
        )
        first = refund_payment(
            payment=payment,
            refund_reference="refund-reference",
            amount=Decimal("10.00"),
            actor=self.user,
        )
        second = refund_payment(
            payment=payment,
            refund_reference="refund-reference",
            amount=Decimal("10.00"),
            actor=self.user,
        )
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Refund.objects.filter(refund_reference="refund-reference").count(), 1)
        payment.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.REFUNDED)
        self.assertEqual(self.order.status, Order.Status.REFUNDED)
