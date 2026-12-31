from rest_framework import status, viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import OpenApiTypes, extend_schema

from catalog.models import Product
from common.exceptions import InsufficientStockError
from common.permissions import IsAdminOrSuperAdmin

from .models import Inventory, InventoryMovement, StockReservation
from .serializers import (
    InventoryAdjustmentSerializer,
    InventoryMovementSerializer,
    InventorySerializer,
    StockReservationSerializer,
)
from .services import adjust_stock, reserve_stock, release_stock


class InventoryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Inventory.objects.select_related("product").all().order_by("id")
    serializer_class = InventorySerializer
    permission_classes = [IsAuthenticated, IsAdminOrSuperAdmin]


class InventoryMovementViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = InventoryMovement.objects.select_related(
        "inventory__product",
        "actor",
    ).all()
    serializer_class = InventoryMovementSerializer
    permission_classes = [IsAuthenticated, IsAdminOrSuperAdmin]


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class InventoryAdjustmentView(APIView):
    permission_classes = [IsAuthenticated, IsAdminOrSuperAdmin]

    @extend_schema(request=InventoryAdjustmentSerializer, responses={200: InventorySerializer})
    def post(self, request):
        serializer = InventoryAdjustmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            product = Product.objects.get(pk=serializer.validated_data["product"])
            inventory = adjust_stock(
                product=product,
                quantity_change=serializer.validated_data["quantity_change"],
                reason=serializer.validated_data["reason"],
                actor=request.user,
            )
        except (Product.DoesNotExist, ValueError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(InventorySerializer(inventory).data)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class ReserveStockView(APIView):
    permission_classes = [IsAuthenticated, IsAdminOrSuperAdmin]

    def post(self, request):
        product_id = request.data.get("product")
        quantity = request.data.get("quantity")
        reservation_key = request.data.get("reservation_key")
        try:
            product = Product.objects.get(pk=product_id)
            reservation = reserve_stock(
                product=product,
                quantity=int(quantity),
                reservation_key=reservation_key,
                user=request.user,
            )
        except (Product.DoesNotExist, TypeError, ValueError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except InsufficientStockError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(
            StockReservationSerializer(reservation).data,
            status=status.HTTP_201_CREATED,
        )


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class ReleaseStockView(APIView):
    permission_classes = [IsAuthenticated, IsAdminOrSuperAdmin]

    def post(self, request, reservation_id):
        try:
            reservation = StockReservation.objects.get(pk=reservation_id)
        except StockReservation.DoesNotExist:
            return Response({"detail": "Reservation not found."}, status=status.HTTP_404_NOT_FOUND)
        released = release_stock(reservation)
        return Response({"released": released})
