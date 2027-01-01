from rest_framework import serializers
from PIL import Image, ImageOps
from io import BytesIO
from uuid import uuid4
from django.core.files.base import ContentFile
from drf_spectacular.utils import extend_schema_field

from .models import Category, Product, ProductImage


class ShallowCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ("id", "name", "slug", "parent", "active", "created_at")
        read_only_fields = ("id", "created_at")


class CategorySerializer(serializers.ModelSerializer):
    children = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ("id", "name", "slug", "parent", "active", "children", "created_at")
        read_only_fields = ("id", "created_at", "children")

    @extend_schema_field(ShallowCategorySerializer(many=True))
    def get_children(self, obj):
        children = getattr(obj, "_prefetched_objects_cache", {}).get("children")
        if children is None:
            children = obj.children.filter(active=True)
        return ShallowCategorySerializer(children, many=True).data


class ProductImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductImage
        fields = ("id", "image", "alt_text", "sort_order", "created_at")
        read_only_fields = ("id", "created_at")


class ProductSerializer(serializers.ModelSerializer):
    category_detail = ShallowCategorySerializer(source="category", read_only=True)
    images = ProductImageSerializer(many=True, read_only=True)

    class Meta:
        model = Product
        fields = (
            "id",
            "name",
            "description",
            "sku",
            "category",
            "category_detail",
            "price",
            "active",
            "images",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "category_detail", "images", "created_at", "updated_at")

    def validate_price(self, value):
        if value < 0:
            raise serializers.ValidationError("Price cannot be negative.")
        return value

    def validate_category(self, value):
        if not value.active:
            raise serializers.ValidationError("The selected category is inactive.")
        return value


class ProductImageCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductImage
        fields = ("id", "product", "image", "alt_text", "sort_order", "created_at")
        read_only_fields = ("id", "created_at")

    def validate_image(self, value):
        if value.size > 5 * 1024 * 1024:
            raise serializers.ValidationError("Image size cannot exceed 5 MB.")
        if value.content_type not in {"image/jpeg", "image/png", "image/webp"}:
            raise serializers.ValidationError("Only JPEG, PNG, and WebP images are allowed.")
        try:
            value.seek(0)
            with Image.open(value) as image:
                format_name = image.format
                if format_name not in {"JPEG", "PNG", "WEBP"} or image.width * image.height > 20_000_000:
                    raise ValueError("Unsupported image type or dimensions.")
                image.load()
                fixed = ImageOps.exif_transpose(image)
                if format_name == "JPEG":
                    fixed = fixed.convert("RGB")
                elif fixed.mode not in {"RGB", "RGBA", "L"}:
                    fixed = fixed.convert("RGBA")
                data = BytesIO()
                fixed.save(data, format=format_name)
                if data.tell() > 5 * 1024 * 1024:
                    raise ValueError("Encoded image exceeds the size limit.")
                extension = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}[format_name]
                return ContentFile(data.getvalue(), name=f"{uuid4().hex}.{extension}")
        except Exception:
            raise serializers.ValidationError("Invalid, unsupported or oversized image file.") from None
