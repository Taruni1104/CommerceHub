from django.db.models import Q
from rest_framework import filters, viewsets
from rest_framework.permissions import AllowAny, IsAuthenticated

from common.permissions import IsAdminOrSuperAdmin

from .models import Category, Product, ProductImage
from .selectors import active_product_queryset, admin_product_queryset, category_queryset
from .serializers import (
    CategorySerializer,
    ProductImageCreateSerializer,
    ProductSerializer,
)


class CategoryViewSet(viewsets.ModelViewSet):
    serializer_class = CategorySerializer

    def get_permissions(self):
        if self.action in {"list", "retrieve"}:
            return [AllowAny()]
        return [IsAuthenticated(), IsAdminOrSuperAdmin()]

    def get_queryset(self):
        if self.action in {"list", "retrieve"}:
            return category_queryset()
        return Category.objects.all().prefetch_related("children")

    def perform_destroy(self, instance):
        instance.active = False
        instance.save(update_fields=["active"])


class ProductViewSet(viewsets.ModelViewSet):
    serializer_class = ProductSerializer
    filter_backends = [filters.OrderingFilter]
    ordering_fields = ["name", "price", "created_at", "updated_at"]
    ordering = ["name"]

    def get_permissions(self):
        if self.action in {"list", "retrieve"}:
            return [AllowAny()]
        return [IsAuthenticated(), IsAdminOrSuperAdmin()]

    def get_queryset(self):
        queryset = active_product_queryset() if self.action in {"list", "retrieve"} else admin_product_queryset()
        search = self.request.query_params.get("search")
        category = self.request.query_params.get("category")
        min_price = self.request.query_params.get("min_price")
        max_price = self.request.query_params.get("max_price")
        if search:
            queryset = queryset.filter(
                Q(name__icontains=search)
                | Q(description__icontains=search)
                | Q(sku__icontains=search)
            )
        if category:
            if category.isdigit():
                queryset = queryset.filter(
                    Q(category_id=int(category)) | Q(category__slug=category)
                )
            else:
                queryset = queryset.filter(category__slug=category)
        if min_price:
            queryset = queryset.filter(price__gte=min_price)
        if max_price:
            queryset = queryset.filter(price__lte=max_price)
        return queryset

    def perform_destroy(self, instance):
        instance.active = False
        instance.save(update_fields=["active", "updated_at"])


class ProductImageViewSet(viewsets.ModelViewSet):
    serializer_class = ProductImageCreateSerializer
    permission_classes = [IsAuthenticated, IsAdminOrSuperAdmin]

    def get_queryset(self):
        return ProductImage.objects.select_related("product").all()


def product_media(request, filename):
    """Serve only registered public product image files, not arbitrary volume paths."""
    from django.http import FileResponse, Http404
    from PIL import Image
    from django.core.exceptions import SuspiciousFileOperation
    if request.method not in {"GET", "HEAD"}:
        raise Http404
    try:
        image = ProductImage.objects.select_related("product").get(image="products/" + filename, product__active=True)
        with image.image.open("rb") as source:
            with Image.open(source) as decoded:
                mime = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}.get(decoded.format)
                if not mime:
                    raise Http404
                decoded.verify()
        response = FileResponse(image.image.open("rb"), content_type=mime)
        response["X-Content-Type-Options"] = "nosniff"
        return response
    except (ProductImage.DoesNotExist, ProductImage.MultipleObjectsReturned, OSError, ValueError, SuspiciousFileOperation):
        raise Http404 from None
