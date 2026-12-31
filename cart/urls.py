from django.urls import path

from .views import ApplyCouponView, CartItemView, CartView

urlpatterns = [
    path("cart/", CartView.as_view(), name="cart"),
    path("cart/items/", CartItemView.as_view(), name="cart-items"),
    path("cart/items/<int:item_id>/", CartItemView.as_view(), name="cart-item"),
    path("cart/coupon/", ApplyCouponView.as_view(), name="cart-coupon"),
]
