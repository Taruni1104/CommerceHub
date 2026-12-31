from rest_framework import serializers

from catalog.models import Product

from .models import Cart, CartItem


class CartItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    sku = serializers.CharField(source="product.sku", read_only=True)
    price = serializers.DecimalField(
        source="product.price",
        max_digits=12,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = CartItem
        fields = ("id", "product", "product_name", "sku", "price", "quantity", "updated_at")
        read_only_fields = ("id", "product_name", "sku", "price", "updated_at")


class AddCartItemSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.all())
    quantity = serializers.IntegerField(min_value=1)


class UpdateCartItemSerializer(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=1)


class CouponApplySerializer(serializers.Serializer):
    code = serializers.CharField(max_length=50)


class CartSerializer(serializers.ModelSerializer):
    items = CartItemSerializer(many=True, read_only=True)
    coupon = serializers.CharField(source="coupon.code", read_only=True, allow_null=True)

    class Meta:
        model = Cart
        fields = ("id", "items", "coupon", "created_at", "updated_at")
        read_only_fields = ("id", "created_at", "updated_at")
