import hashlib
import hmac

from django.conf import settings
from rest_framework import status, viewsets
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import OpenApiParameter, OpenApiTypes, extend_schema

from common.permissions import IsAdminOrSuperAdmin
from orders.models import Order

from .models import Payment
from .serializers import (
    PaymentInitiateSerializer,
    PaymentSerializer,
    PaymentSimulateSerializer,
    PaymentWebhookSerializer,
    RefundCreateSerializer,
    RefundSerializer,
)
from .services import PaymentError, initiate_payment, process_payment_event, refund_payment


@extend_schema(parameters=[
    OpenApiParameter(name="id", type=int, location=OpenApiParameter.PATH)
])
class PaymentViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = PaymentSerializer
    permission_classes = [IsAuthenticated]
    lookup_field = "id"
    lookup_url_kwarg = "id"

    def get_queryset(self):
        queryset = Payment.objects.select_related("order").all()
        if self.request.user.role in {"admin", "super_admin"}:
            return queryset
        return queryset.filter(order__user=self.request.user)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class PaymentInitiateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = PaymentInitiateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            order = Order.objects.get(pk=serializer.validated_data["order"])
            if request.user.role == "customer" and order.user_id != request.user.id:
                raise Order.DoesNotExist
            payment = initiate_payment(order=order)
        except Order.DoesNotExist:
            return Response({"detail": "Order not found."}, status=status.HTTP_404_NOT_FOUND)
        except PaymentError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(PaymentSerializer(payment).data, status=status.HTTP_201_CREATED)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class PaymentSimulateView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=PaymentSimulateSerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        serializer = PaymentSimulateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            order = Order.objects.get(pk=serializer.validated_data["order"])
            if request.user.role == "customer" and order.user_id != request.user.id:
                raise Order.DoesNotExist
            payment = initiate_payment(order=order)
            event = process_payment_event(
                transaction_reference=payment.transaction_reference,
                status=serializer.validated_data["status"],
                event_identifier=serializer.validated_data["event_identifier"],
                payload={"simulated": True, "status": serializer.validated_data["status"]},
            )
            payment.refresh_from_db()
        except Order.DoesNotExist:
            return Response({"detail": "Order not found."}, status=status.HTTP_404_NOT_FOUND)
        except (PaymentError, Payment.DoesNotExist) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {
                "payment": PaymentSerializer(payment).data,
                "event_processed": event.processed,
            }
        )


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class PaymentWebhookView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        # Mock gateway callbacks use a separate server-side HMAC secret.
        secret = settings.SIMULATED_WEBHOOK_SECRET
        signature = request.headers.get("X-CommerceHub-Signature", "")
        if not secret or not hmac.compare_digest(signature, hmac.new(secret.encode(), request.body, hashlib.sha256).hexdigest()):
            return Response({"detail": "Invalid callback signature."}, status=status.HTTP_403_FORBIDDEN)
        serializer = PaymentWebhookSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            event = process_payment_event(
                transaction_reference=serializer.validated_data["transaction_reference"],
                status=serializer.validated_data["status"],
                event_identifier=serializer.validated_data["event_identifier"],
                payload={"simulated_webhook": True},
            )
        except (Payment.DoesNotExist, PaymentError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"event_processed": event.processed})


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class RefundView(APIView):
    permission_classes = [IsAuthenticated, IsAdminOrSuperAdmin]

    def post(self, request, payment_id):
        serializer = RefundCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            payment = Payment.objects.select_related("order").get(pk=payment_id)
            refund = refund_payment(
                payment=payment,
                refund_reference=serializer.validated_data["refund_reference"],
                amount=serializer.validated_data["amount"],
                actor=request.user,
            )
        except Payment.DoesNotExist:
            return Response({"detail": "Payment not found."}, status=status.HTTP_404_NOT_FOUND)
        except PaymentError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(RefundSerializer(refund).data, status=status.HTTP_201_CREATED)
