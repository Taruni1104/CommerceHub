from rest_framework import serializers

from .models import Inventory, InventoryMovement, StockReservation


class InventorySerializer(serializers.ModelSerializer):
    product_sku = serializers.CharField(source="product.sku", read_only=True)
    product_name = serializers.CharField(source="product.name", read_only=True)
    available = serializers.IntegerField(read_only=True)

    class Meta:
        model = Inventory
        fields = (
            "id",
            "product",
            "product_sku",
            "product_name",
            "on_hand",
            "reserved",
            "available",
            "low_stock_threshold",
            "updated_at",
        )
        read_only_fields = ("id", "product", "on_hand", "reserved", "updated_at")


class InventoryAdjustmentSerializer(serializers.Serializer):
    product = serializers.IntegerField()
    quantity_change = serializers.IntegerField()
    reason = serializers.CharField(max_length=255)


class InventoryMovementSerializer(serializers.ModelSerializer):
    actor_email = serializers.CharField(source="actor.email", read_only=True)
    product_sku = serializers.CharField(source="inventory.product.sku", read_only=True)

    class Meta:
        model = InventoryMovement
        fields = (
            "id",
            "actor_email",
            "product_sku",
            "quantity_change",
            "previous_on_hand",
            "resulting_on_hand",
            "reason",
            "created_at",
        )


class StockReservationSerializer(serializers.ModelSerializer):
    product_sku = serializers.CharField(source="product.sku", read_only=True)

    class Meta:
        model = StockReservation
        fields = (
            "id",
            "product",
            "product_sku",
            "reservation_key",
            "quantity",
            "status",
            "expires_at",
            "created_at",
            "released_at",
        )
        read_only_fields = ("id", "status", "created_at", "released_at")
