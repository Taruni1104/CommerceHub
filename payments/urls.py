from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    PaymentInitiateView,
    PaymentSimulateView,
    PaymentViewSet,
    PaymentWebhookView,
    RefundView,
    RazorpayVerifyView,
    RazorpayWebhookView,
)

router = DefaultRouter()
router.register("payments", PaymentViewSet, basename="payment")

urlpatterns = [
    path("payments/initiate/", PaymentInitiateView.as_view(), name="payment-initiate"),
    path("payments/simulate/", PaymentSimulateView.as_view(), name="payment-simulate"),
    path("payments/razorpay/verify/", RazorpayVerifyView.as_view(), name="razorpay-verify"),
    path("payments/razorpay/webhook/", RazorpayWebhookView.as_view(), name="razorpay-webhook"),
    path("payments/webhook/", PaymentWebhookView.as_view(), name="payment-webhook"),
    path("payments/<int:payment_id>/refund/", RefundView.as_view(), name="payment-refund"),
    path("", include(router.urls)),
]
