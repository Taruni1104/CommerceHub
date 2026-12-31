from django.urls import path

from .views import (
    ApplyCouponView,
    CartItemCollectionView,
    CartItemDetailView,
    CartView,
)

urlpatterns = [
    path("cart/", CartView.as_view(), name="cart"),
    path("cart/items/", CartItemCollectionView.as_view(), name="cart-items"),
    path("cart/items/<int:item_id>/", CartItemDetailView.as_view(), name="cart-item"),
    path("cart/coupon/", ApplyCouponView.as_view(), name="cart-coupon"),
]
