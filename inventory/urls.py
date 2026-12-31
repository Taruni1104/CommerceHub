from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    InventoryAdjustmentView,
    InventoryMovementViewSet,
    InventoryViewSet,
    ReleaseStockView,
    ReserveStockView,
)

router = DefaultRouter()
router.register("inventory", InventoryViewSet, basename="inventory")
router.register("inventory-movements", InventoryMovementViewSet, basename="inventory-movement")

urlpatterns = [
    path("inventory/adjust/", InventoryAdjustmentView.as_view(), name="inventory-adjust"),
    path("inventory/reserve/", ReserveStockView.as_view(), name="inventory-reserve"),
    path(
        "inventory/reservations/<int:reservation_id>/release/",
        ReleaseStockView.as_view(),
        name="inventory-release",
    ),
    path("", include(router.urls)),
]
