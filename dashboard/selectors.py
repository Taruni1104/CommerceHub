from decimal import Decimal
from datetime import timedelta

from django.db.models import Count, F, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.utils import timezone

from accounts.models import User
from catalog.models import Product
from inventory.models import Inventory
from orders.models import Order
from payments.models import Payment, Refund


def dashboard_metrics() -> dict:
    succeeded = Payment.objects.filter(status=Payment.Status.SUCCEEDED)
    refunded = Refund.objects.filter(status=Refund.Status.SUCCEEDED)
    revenue = (succeeded.aggregate(total=Sum("amount"))["total"] or Decimal("0")) - (
        refunded.aggregate(total=Sum("amount"))["total"] or Decimal("0")
    )
    return {
        "total_customers": User.objects.filter(role=User.Role.CUSTOMER).count(),
        "active_products": Product.objects.filter(active=True).count(),
        "total_orders": Order.objects.count(),
        "revenue": revenue,
        "pending_orders": Order.objects.filter(
            status__in={
                Order.Status.PENDING,
                Order.Status.CONFIRMED,
                Order.Status.PROCESSING,
            }
        ).count(),
        "cancelled_orders": Order.objects.filter(status=Order.Status.CANCELLED).count(),
        "low_stock_products": Inventory.objects.filter(
            on_hand__lte=F("reserved") + F("low_stock_threshold")
        ).count(),
    }


def recent_orders(limit=10):
    return Order.objects.select_related("user").order_by("-created_at")[:limit]


def recent_transactions(limit=10):
    return Payment.objects.select_related("order__user").order_by("-created_at")[:limit]


def daily_sales(days=30):
    start = timezone.now() - timedelta(days=days)
    return (
        Payment.objects.filter(
            status=Payment.Status.SUCCEEDED,
            created_at__gte=start,
        )
        .annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(revenue=Sum("amount"), transactions=Count("id"))
        .order_by("day")
    )


def monthly_sales(months=12):
    start = timezone.now() - timedelta(days=months * 31)
    return (
        Payment.objects.filter(
            status=Payment.Status.SUCCEEDED,
            created_at__gte=start,
        )
        .annotate(month=TruncMonth("created_at"))
        .values("month")
        .annotate(revenue=Sum("amount"), transactions=Count("id"))
        .order_by("month")
    )
