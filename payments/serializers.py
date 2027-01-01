from rest_framework import serializers

from .models import Payment, PaymentEvent, Refund


class PaymentSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order.order_number", read_only=True)

    class Meta:
        model = Payment
        fields = (
            "id",
            "order",
            "order_number",
            "transaction_reference",
            "provider",
            "gateway_payment_id",
            "amount",
            "status",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class PaymentInitiateSerializer(serializers.Serializer):
    order = serializers.IntegerField()


class PaymentSimulateSerializer(serializers.Serializer):
    order = serializers.IntegerField()
    status = serializers.ChoiceField(choices=["succeeded", "failed"])
    event_identifier = serializers.CharField(max_length=100)


class PaymentWebhookSerializer(serializers.Serializer):
    transaction_reference = serializers.CharField(max_length=100)
    status = serializers.ChoiceField(choices=["succeeded", "failed"])
    event_identifier = serializers.CharField(max_length=100)


class RefundSerializer(serializers.ModelSerializer):
    class Meta:
        model = Refund
        fields = (
            "id",
            "payment",
            "refund_reference",
            "amount",
            "status",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class RefundCreateSerializer(serializers.Serializer):
    refund_reference = serializers.CharField(max_length=100)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0)


class RazorpayVerifySerializer(serializers.Serializer):
    order = serializers.IntegerField()
    razorpay_order_id = serializers.CharField(max_length=100)
    razorpay_payment_id = serializers.CharField(max_length=100)
    razorpay_signature = serializers.RegexField(r"^[a-fA-F0-9]{64}$", max_length=64)
