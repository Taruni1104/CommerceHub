from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import CancelOrderView, CheckoutView, OrderStatusView, OrderViewSet

router = DefaultRouter()
router.register("orders", OrderViewSet, basename="order")

urlpatterns = [
    path("checkout/", CheckoutView.as_view(), name="checkout"),
    path("orders/<int:order_id>/cancel/", CancelOrderView.as_view(), name="order-cancel"),
    path("orders/<int:order_id>/status/", OrderStatusView.as_view(), name="order-status"),
    path("", include(router.urls)),
]
