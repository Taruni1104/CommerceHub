import csv

from django.http import HttpResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import OpenApiTypes, extend_schema

from common.permissions import IsAdminOrSuperAdmin
from orders.models import Order

from .selectors import (
    best_selling_products,
    customer_purchase_history,
    daily_sales_report,
    monthly_revenue_report,
    order_status_distribution,
    top_categories,
)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class ReportView(APIView):
    permission_classes = [IsAuthenticated, IsAdminOrSuperAdmin]

    def get(self, request, report):
        if report == "sales":
            data = list(daily_sales_report())
        elif report == "monthly":
            data = list(monthly_revenue_report())
        elif report == "products":
            data = list(best_selling_products())
        elif report == "categories":
            data = list(top_categories())
        elif report == "orders":
            data = list(order_status_distribution())
        else:
            return Response({"detail": "Unknown report."}, status=404)
        return Response(data)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class CustomerReportView(APIView):
    permission_classes = [IsAuthenticated, IsAdminOrSuperAdmin]

    def get(self, request, customer_id):
        orders = customer_purchase_history(customer_id)
        return Response(
            [
                {
                    "id": order.id,
                    "order_number": order.order_number,
                    "total": order.total,
                    "status": order.status,
                    "created_at": order.created_at,
                    "items": [
                        {
                            "sku": item.sku_snapshot,
                            "name": item.product_name_snapshot,
                            "quantity": item.quantity,
                            "final_total": item.final_total_snapshot,
                        }
                        for item in order.items.all()
                    ],
                }
                for order in orders
            ]
        )


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class OrderCSVView(APIView):
    permission_classes = [IsAuthenticated, IsAdminOrSuperAdmin]

    def get(self, request):
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="orders.csv"'
        writer = csv.writer(response)
        writer.writerow(["order_number", "customer", "total", "status", "created_at"])
        for order in Order.objects.select_related("user").order_by("-created_at"):
            writer.writerow(
                [
                    order.order_number,
                    order.user.email,
                    order.total,
                    order.status,
                    order.created_at.isoformat(),
                ]
            )
        return response
