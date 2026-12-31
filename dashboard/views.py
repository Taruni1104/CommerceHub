from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import OpenApiTypes, extend_schema

from common.permissions import IsAdminOrSuperAdmin

from .selectors import (
    daily_sales,
    dashboard_metrics,
    monthly_sales,
    recent_orders,
    recent_transactions,
)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class DashboardView(APIView):
    permission_classes = [IsAuthenticated, IsAdminOrSuperAdmin]

    def get(self, request):
        return Response(
            {
                "metrics": dashboard_metrics(),
                "recent_orders": [
                    {
                        "id": order.id,
                        "order_number": order.order_number,
                        "customer": order.user.email,
                        "total": order.total,
                        "status": order.status,
                        "created_at": order.created_at,
                    }
                    for order in recent_orders()
                ],
                "recent_transactions": [
                    {
                        "id": payment.id,
                        "transaction_reference": payment.transaction_reference,
                        "customer": payment.order.user.email,
                        "amount": payment.amount,
                        "status": payment.status,
                        "created_at": payment.created_at,
                    }
                    for payment in recent_transactions()
                ],
                "daily_sales": list(daily_sales()),
                "monthly_sales": list(monthly_sales()),
            }
        )
