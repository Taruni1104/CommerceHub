import hashlib
import hmac
import json
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from accounts.models import UserAddress
from cart.models import Cart, CartItem
from catalog.models import Category, Product
from inventory.models import Inventory, StockReservation
from inventory.services import expire_stock_reservations
from orders.models import Order
from orders.services import checkout
from payments.models import Payment, PaymentEvent
from payments.services import initiate_payment
from payments import gateway

@override_settings(PAYMENT_PROVIDER="razorpay", RAZORPAY_KEY_ID="rzp_test_placeholder",
                   RAZORPAY_KEY_SECRET="test-secret-only", RAZORPAY_WEBHOOK_SECRET="different-webhook-test-secret")
class RazorpayTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_user(username="rp",email="rp@example.test",password="StrongPass!123")
        address=UserAddress.objects.create(user=self.user,line1="Test",city="City",state="State",postal_code="12345",country="India")
        product=Product.objects.create(name="Test",sku="RP-1",category=Category.objects.create(name="Test",slug="rp"),price=Decimal("15.00"))
        self.stock=Inventory.objects.create(product=product,on_hand=2)
        CartItem.objects.create(cart=Cart.objects.create(user=self.user),product=product,quantity=1)
        self.order=checkout(user=self.user,idempotency_key="rp-order-key",billing_address=address,shipping_address=address)
        self.client=APIClient();self.client.force_authenticate(self.user)
        self.response_data={"id":"pay_TestPayment","order_id":"order_TestOrder","amount":1500,"currency":"INR","status":"captured","captured":True}
    def begin(self):
        with patch("payments.gateway.request_gateway",return_value={"id":"order_TestOrder","amount":1500,"currency":"INR"}) as provider:
            response=self.client.post("/api/payments/initiate/",{"order":self.order.id},format="json")
            self.assertEqual(response.status_code,201)
            provider.assert_called_once_with("orders",{"amount":1500,"currency":"INR","receipt":self.order.order_number,"partial_payment":False})
        self.assertEqual(response.data["checkout"]["key"],"rzp_test_placeholder")
        self.assertNotIn("test-secret-only",str(response.data))
        return Payment.objects.get(order=self.order)
    def payload(self,signature=None):
        return {"order":self.order.id,"razorpay_order_id":"order_TestOrder","razorpay_payment_id":"pay_TestPayment",
                "razorpay_signature":signature or hmac.new(b"test-secret-only",b"order_TestOrder|pay_TestPayment",hashlib.sha256).hexdigest()}
    def verify(self, data=None, signature=None):
        with patch("payments.gateway.request_gateway",return_value=data or self.response_data):
            return self.client.post("/api/payments/razorpay/verify/",self.payload(signature),format="json")
    def test_capture_verified_once_and_mock_disabled(self):
        payment=self.begin()
        with patch("payments.gateway.request_gateway") as provider:
            self.assertEqual(self.client.post("/api/payments/initiate/",{"order":self.order.id},format="json").status_code,201)
            provider.assert_not_called()
        self.assertEqual(self.client.post("/api/payments/simulate/",{"order":self.order.id,"status":"succeeded","event_identifier":"spoof"},format="json").status_code,403)
        self.assertEqual(self.verify().status_code,200)
        self.assertEqual(self.verify().status_code,200)
        self.stock.refresh_from_db();self.order.refresh_from_db();payment.refresh_from_db()
        self.assertEqual((self.stock.on_hand,self.stock.reserved),(1,0))
        self.assertEqual((self.order.status,payment.status),(Order.Status.CONFIRMED,Payment.Status.SUCCEEDED))
        self.assertEqual(payment.gateway_payment_id,"pay_TestPayment")
        self.assertEqual(PaymentEvent.objects.filter(payment=payment).count(),1)
    def test_invalid_signature_and_provider_mismatch_refused(self):
        self.begin()
        self.assertEqual(self.verify(signature="0"*64).status_code,400)
        for change in [{"amount":1},{"currency":"USD"},{"order_id":"order_Other"},{"captured":False},{"status":"authorized"}]:
            self.assertEqual(self.verify(data={**self.response_data,**change}).status_code,400)
        self.order.refresh_from_db();self.stock.refresh_from_db()
        self.assertEqual(self.order.status,Order.Status.PENDING)
        self.assertEqual((self.stock.on_hand,self.stock.reserved),(2,1))
    def test_late_capture_persisted_for_manual_review_not_fulfilled(self):
        payment=self.begin()
        StockReservation.objects.filter(order=self.order).update(expires_at=timezone.now())
        expire_stock_reservations()
        self.assertEqual(self.verify().data["status"],"review")
        self.assertEqual(self.verify().data["status"],"review")
        payment.refresh_from_db();self.stock.refresh_from_db()
        self.assertEqual(payment.gateway_payment_id,"pay_TestPayment")
        self.assertEqual((self.stock.on_hand,self.stock.reserved),(2,0))
    def test_signed_webhook_provider_fetch_keeps_event_idempotent(self):
        self.begin()
        body=json.dumps({"event":"payment.captured","payload":{"payment":{"entity":{"order_id":"order_TestOrder","id":"pay_TestPayment"}}}}).encode()
        anonymous=APIClient()
        url="/api/payments/razorpay/webhook/"
        self.assertEqual(anonymous.post(url,body,content_type="application/json").status_code,403)
        signature=hmac.new(b"different-webhook-test-secret",body,hashlib.sha256).hexdigest()
        with patch("payments.gateway.request_gateway",return_value=self.response_data):
            for _ in range(2):
                self.assertEqual(anonymous.post(url,body,content_type="application/json",HTTP_X_RAZORPAY_SIGNATURE=signature).status_code,200)
        self.assertEqual(PaymentEvent.objects.count(),1)
    @override_settings(RAZORPAY_KEY_ID="rzp_live_not_allowed")
    def test_live_key_is_never_used(self):
        with self.assertRaises(gateway.GatewayError):
            gateway.test_credentials()
    def test_nonowner_cannot_verify_payment(self):
        self.begin()
        other=get_user_model().objects.create_user(username="other",email="other@example.test",password="StrongPass!123")
        self.client.force_authenticate(other)
        self.assertEqual(self.verify().status_code,404)
