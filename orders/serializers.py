from rest_framework import serializers
from django.urls import reverse

from .models import Order, OrderItem, OrderStatusHistory


class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = (
            "id",
            "product_name_snapshot",
            "sku_snapshot",
            "unit_price_snapshot",
            "quantity",
            "discount_snapshot",
            "final_total_snapshot",
        )


class OrderStatusHistorySerializer(serializers.ModelSerializer):
    changed_by_email = serializers.CharField(source="changed_by.email", read_only=True)

    class Meta:
        model = OrderStatusHistory
        fields = (
            "id",
            "from_status",
            "to_status",
            "changed_by_email",
            "reason",
            "created_at",
        )


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    status_history = OrderStatusHistorySerializer(many=True, read_only=True)
    invoice_available = serializers.SerializerMethodField()
    invoice_url = serializers.SerializerMethodField()
    invoice_delivery_status = serializers.SerializerMethodField()

    def get_invoice_available(self, obj) -> bool:
        return hasattr(obj, "invoice")

    def get_invoice_url(self, obj) -> str | None:
        return reverse("order-invoice", kwargs={"order_id": obj.pk}) if self.get_invoice_available(obj) else None

    def get_invoice_delivery_status(self, obj) -> str | None:
        delivery = getattr(getattr(obj, "invoice", None), "email_delivery", None)
        return delivery.status if delivery else None

    class Meta:
        model = Order
        fields = (
            "id",
            "order_number",
            "total",
            "discount_amount",
            "payment_reference",
            "status",
            "billing_address_snapshot",
            "shipping_address_snapshot",
            "items",
            "status_history",
            "invoice_available",
            "invoice_url",
            "invoice_delivery_status",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class CheckoutSerializer(serializers.Serializer):
    idempotency_key = serializers.CharField(max_length=100)
    billing_address = serializers.IntegerField()
    shipping_address = serializers.IntegerField()


class OrderStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Order.Status.choices)
    reason = serializers.CharField(max_length=255, required=False, default="")
