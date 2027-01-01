import hashlib
import hmac
import json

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
    RazorpayVerifySerializer,
)
from .services import PaymentError, initiate_payment, process_payment_event, refund_payment, verify_razorpay_payment
from .gateway import amount_minor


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
        data = PaymentSerializer(payment).data
        if payment.provider == "razorpay" and payment.status == Payment.Status.PENDING and settings.PAYMENT_PROVIDER == "razorpay":
            data["checkout"] = {"key": settings.RAZORPAY_KEY_ID, "order_id": payment.transaction_reference,
                "amount": amount_minor(payment.amount), "currency": "INR", "name": "CommerceHub TEST"}
        return Response(data, status=status.HTTP_201_CREATED)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class PaymentSimulateView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=PaymentSimulateSerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        if settings.PAYMENT_PROVIDER != "mock":
            return Response({"detail": "Mock payment is disabled."}, status=403)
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
        if settings.PAYMENT_PROVIDER != "mock":
            return Response({"detail": "Mock callback is disabled."}, status=403)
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


class RazorpayVerifyView(APIView):
    permission_classes = [IsAuthenticated]
    @extend_schema(request=RazorpayVerifySerializer, responses=PaymentSerializer)
    def post(self, request):
        serializer = RazorpayVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            payment = Payment.objects.select_related("order").get(order_id=data["order"], order__user=request.user, provider="razorpay")
            if payment.transaction_reference != data["razorpay_order_id"]:
                raise PaymentError("Payment order mismatch.")
            verify_razorpay_payment(payment=payment, provider_payment_id=data["razorpay_payment_id"], signature=data["razorpay_signature"])
            payment.refresh_from_db()
        except Payment.DoesNotExist:
            return Response({"detail": "Payment not found."}, status=404)
        except PaymentError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(PaymentSerializer(payment).data, status=200)


class RazorpayWebhookView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        secret = settings.RAZORPAY_WEBHOOK_SECRET
        signature = request.headers.get("X-Razorpay-Signature", "")
        if settings.PAYMENT_PROVIDER != "razorpay" or not secret or not hmac.compare_digest(signature, hmac.new(secret.encode(), request.body, hashlib.sha256).hexdigest()):
            return Response({"detail": "Invalid webhook signature."}, status=403)
        try:
            event = json.loads(request.body)
            if event.get("event") != "payment.captured":
                return Response({"processed": False})
            entity = event["payload"]["payment"]["entity"]
            payment = Payment.objects.get(transaction_reference=entity["order_id"], provider="razorpay")
            verify_razorpay_payment(payment=payment, provider_payment_id=entity["id"], webhook=True)
        except (ValueError, TypeError, AttributeError, KeyError, Payment.DoesNotExist, PaymentError):
            return Response({"detail": "Webhook payment could not be verified; retry/reconcile."}, status=400)
        return Response({"processed": True})
