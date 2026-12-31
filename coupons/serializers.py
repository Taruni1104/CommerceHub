from rest_framework import serializers
from .models import Coupon


class CouponManagementSerializer(serializers.ModelSerializer):
    class Meta:
        model = Coupon
        fields = ("id", "code", "start_at", "expires_at", "usage_limit", "minimum_order_value",
                  "discount_type", "discount_value", "maximum_discount", "active")

    def validate(self, attrs):
        def value(key, default=None):
            return attrs.get(key, getattr(self.instance, key, default))
        if value("start_at") >= value("expires_at"):
            raise serializers.ValidationError("Expiry must follow start date.")
        for name in ("discount_value", "minimum_order_value", "maximum_discount", "usage_limit"):
            if value(name) is not None and value(name) < 0:
                raise serializers.ValidationError({name: "Cannot be negative."})
        if value("discount_type") == Coupon.DiscountType.PERCENTAGE and value("discount_value") > 100:
            raise serializers.ValidationError({"discount_value": "Percentage cannot exceed 100."})
        return attrs
