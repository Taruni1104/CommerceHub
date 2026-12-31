from django.db.models import Count, F, Sum
from django.db.models.functions import TruncDate, TruncMonth

from accounts.models import User
from orders.models import Order, OrderItem
from payments.models import Payment


PAID_STATUSES = {
    Order.Status.CONFIRMED,
    Order.Status.PROCESSING,
    Order.Status.SHIPPED,
    Order.Status.DELIVERED,
    Order.Status.REFUNDED,
}


def daily_sales_report():
    return (
        Payment.objects.filter(status=Payment.Status.SUCCEEDED)
        .annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(revenue=Sum("amount"), transactions=Count("id"))
        .order_by("day")
    )


def monthly_revenue_report():
    return (
        Payment.objects.filter(status=Payment.Status.SUCCEEDED)
        .annotate(month=TruncMonth("created_at"))
        .values("month")
        .annotate(revenue=Sum("amount"), transactions=Count("id"))
        .order_by("month")
    )


def best_selling_products():
    return (
        OrderItem.objects.filter(order__status__in=PAID_STATUSES)
        .values("product_id", "product_name_snapshot", "sku_snapshot")
        .annotate(quantity_sold=Sum("quantity"), revenue=Sum("final_total_snapshot"))
        .order_by("-quantity_sold")
    )


def top_categories():
    return (
        OrderItem.objects.filter(order__status__in=PAID_STATUSES)
        .values("product__category_id", "product__category__name")
        .annotate(quantity_sold=Sum("quantity"), revenue=Sum("final_total_snapshot"))
        .order_by("-revenue")
    )


def order_status_distribution():
    return (
        Order.objects.values("status")
        .annotate(count=Count("id"))
        .order_by("status")
    )


def customer_purchase_history(customer_id):
    return (
        Order.objects.filter(user_id=customer_id)
        .select_related("user")
        .prefetch_related("items")
        .order_by("-created_at")
    )
