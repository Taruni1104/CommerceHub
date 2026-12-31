from rest_framework import status, viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import OpenApiParameter, OpenApiTypes, extend_schema

from accounts.models import UserAddress
from cart.services import CartValidationError
from common.exceptions import InsufficientStockError
from common.permissions import IsAdminOrSuperAdmin

from .models import Order
from .serializers import (
    CheckoutSerializer,
    OrderSerializer,
    OrderStatusSerializer,
)
from .services import (
    CheckoutError,
    CheckoutIdempotencyError,
    cancel_order,
    change_order_status,
    checkout,
)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class CheckoutView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=CheckoutSerializer, responses={201: OrderSerializer})
    def post(self, request):
        serializer = CheckoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            billing = UserAddress.objects.get(
                pk=serializer.validated_data["billing_address"],
                user=request.user,
            )
            shipping = UserAddress.objects.get(
                pk=serializer.validated_data["shipping_address"],
                user=request.user,
            )
            order = checkout(
                user=request.user,
                idempotency_key=serializer.validated_data["idempotency_key"],
                billing_address=billing,
                shipping_address=shipping,
            )
        except UserAddress.DoesNotExist:
            return Response(
                {"detail": "Address not found or not owned by current user."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except CheckoutIdempotencyError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except (CartValidationError, InsufficientStockError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except CheckoutError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(OrderSerializer(order).data, status=status.HTTP_201_CREATED)


@extend_schema(parameters=[
    OpenApiParameter(name="id", type=int, location=OpenApiParameter.PATH)
])
class OrderViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = OrderSerializer
    permission_classes = [IsAuthenticated]
    lookup_field = "id"
    lookup_url_kwarg = "id"

    def get_queryset(self):
        queryset = Order.objects.select_related("user").prefetch_related(
            "items",
            "status_history__changed_by",
        )
        if self.request.user.role in {"admin", "super_admin"}:
            return queryset
        return queryset.filter(user=self.request.user)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class CancelOrderView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, order_id):
        try:
            order = Order.objects.get(pk=order_id)
            if request.user.role == "customer" and order.user_id != request.user.id:
                raise Order.DoesNotExist
            order = cancel_order(order=order, actor=request.user)
        except Order.DoesNotExist:
            return Response({"detail": "Order not found."}, status=status.HTTP_404_NOT_FOUND)
        except CheckoutError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(OrderSerializer(order).data)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class OrderStatusView(APIView):
    permission_classes = [IsAuthenticated, IsAdminOrSuperAdmin]

    def post(self, request, order_id):
        serializer = OrderStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            order = Order.objects.get(pk=order_id)
            if serializer.validated_data["status"] in {Order.Status.CONFIRMED, Order.Status.PAYMENT_FAILED, Order.Status.REFUNDED}:
                raise CheckoutError("Payment-related statuses are set by the payment service.")
            if serializer.validated_data["status"] == Order.Status.CANCELLED:
                order = cancel_order(order=order, actor=request.user)
                return Response(OrderSerializer(order).data)
            order = change_order_status(
                order=order,
                to_status=serializer.validated_data["status"],
                actor=request.user,
                reason=serializer.validated_data["reason"],
            )
        except Order.DoesNotExist:
            return Response({"detail": "Order not found."}, status=status.HTTP_404_NOT_FOUND)
        except CheckoutError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(OrderSerializer(order).data)
