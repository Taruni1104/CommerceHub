from django.db.models import Prefetch, QuerySet

from .models import Category, Product, ProductImage


def active_product_queryset() -> QuerySet:
    return (
        Product.objects.filter(active=True)
        .select_related("category")
        .prefetch_related(
            Prefetch(
                "images",
                queryset=ProductImage.objects.order_by("sort_order", "id"),
            )
        )
    )


def admin_product_queryset() -> QuerySet:
    return (
        Product.objects.all()
        .select_related("category")
        .prefetch_related(
            Prefetch(
                "images",
                queryset=ProductImage.objects.order_by("sort_order", "id"),
            )
        )
    )


def category_queryset() -> QuerySet:
    return Category.objects.filter(active=True).prefetch_related(
        Prefetch(
            "children",
            queryset=Category.objects.filter(active=True).order_by("name"),
        )
    )
