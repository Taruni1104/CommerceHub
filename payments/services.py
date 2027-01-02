from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from inventory.models import StockReservation
from inventory.services import consume_stock, release_stock
from orders.models import Order
from orders.services import change_order_status
from orders.invoices import issue_invoice

from .models import Payment, PaymentEvent, Refund
from . import gateway


class PaymentError(Exception):
    pass


@transaction.atomic
def initiate_payment(*, order: Order) -> Payment:
    order = Order.objects.select_for_update().get(pk=order.pk)
    existing = Payment.objects.filter(order=order).first()
    if existing:
        return existing
    if settings.PAYMENT_PROVIDER not in {"mock", "razorpay"}:
        raise PaymentError("Payments are not configured.")
    if order.status != Order.Status.PENDING:
        raise PaymentError("Payment can only be initiated for a pending order.")
    if settings.PAYMENT_PROVIDER == "razorpay":
        reservations = list(order.stock_reservations.select_for_update())
        if not reservations or any(r.status != StockReservation.Status.ACTIVE or r.expires_at <= timezone.now() for r in reservations):
            raise PaymentError("Stock reservation is missing or expired; create a new checkout.")
        try:
            reference = gateway.create_order(order)
        except gateway.GatewayError as exc:
            raise PaymentError(str(exc)) from None
    else:
        reference = f"SIM-{uuid4().hex[:24].upper()}"
    try:
        with transaction.atomic():
            return Payment.objects.create(
                order=order,
                transaction_reference=reference,
                provider=settings.PAYMENT_PROVIDER,
                idempotency_key=f"payment:{order.id}",
                amount=order.total,
            )
    except IntegrityError:
        existing = Payment.objects.filter(order=order).first()
        if existing:
            return existing
        raise PaymentError("Payment initiation failed.")


@transaction.atomic
def process_payment_event(
    *,
    transaction_reference: str,
    status: str,
    event_identifier: str,
    payload: dict,
    provider: str = "mock",
    gateway_payment_id=None,
) -> PaymentEvent:
    payment_id, order_id = Payment.objects.values_list("pk", "order_id").get(
        transaction_reference=transaction_reference)
    order = Order.objects.select_for_update().get(pk=order_id)
    payment = Payment.objects.select_for_update().get(pk=payment_id)
    if payment.provider != provider:
        raise PaymentError("Payment provider mismatch.")
    if provider == "razorpay" and (not gateway_payment_id or status != "succeeded"):
        raise PaymentError("A captured provider payment must be verified.")
    if payment.gateway_payment_id and payment.gateway_payment_id != gateway_payment_id:
        raise PaymentError("A different payment was already recorded for this order.")
    if status not in {"succeeded", "failed"}:
        raise PaymentError("Unsupported payment status.")
    payload = {**payload, "status": status}
    def validate_replay(existing):
        if existing.payment_id != payment.id or existing.payload.get("status") != status:
            raise PaymentError("Event identifier was used with different payment data.")
        return existing
    event = PaymentEvent.objects.select_for_update().filter(
        event_identifier=event_identifier
    ).first()
    if event:
        if event.processed:
            return validate_replay(event)
    else:
        try:
            with transaction.atomic():
                event = PaymentEvent.objects.create(
                    event_identifier=event_identifier,
                    payload=payload,
                )
        except IntegrityError:
            event = PaymentEvent.objects.select_for_update().get(
                event_identifier=event_identifier
            )
            if event.processed:
                return validate_replay(event)

    event.payment = payment
    event.payload = payload
    event.save(update_fields=["payment", "payload"])

    if provider == "razorpay" and payment.status == Payment.Status.REVIEW and payment.gateway_payment_id == gateway_payment_id:
        event.processed = True
        event.processed_at = timezone.now()
        event.save(update_fields=["processed", "processed_at"])
        return event
    if payment.status == status:
        event.processed = True
        event.processed_at = timezone.now()
        event.save(update_fields=["processed", "processed_at"])
        return event
    if provider == "razorpay":
        reservations = list(order.stock_reservations.select_for_update().order_by("product_id"))
        if payment.status != Payment.Status.PENDING or order.status != Order.Status.PENDING or not reservations or any(r.status != StockReservation.Status.ACTIVE or r.expires_at <= timezone.now() for r in reservations):
            # The capture is real in the provider's test ledger, but stock can no longer be fulfilled.
            # Persist an auditable reconciliation status; never confirm or consume unreserved stock.
            payment.status = Payment.Status.REVIEW
            payment.gateway_payment_id = gateway_payment_id
            payment.save(update_fields=["status", "gateway_payment_id", "updated_at"])
            for reservation in reservations:
                if reservation.status == StockReservation.Status.ACTIVE:
                    release_stock(reservation)
            if order.status == Order.Status.PENDING:
                change_order_status(order=order, to_status=Order.Status.PAYMENT_FAILED, actor=order.user,
                                    reason="Captured after reservation expiry; requires reconciliation.")
            event.processed = True
            event.processed_at = timezone.now()
            event.save(update_fields=["processed", "processed_at"])
            return event
    if payment.status != Payment.Status.PENDING or order.status != Order.Status.PENDING:
        raise PaymentError("Payment is terminal or order is no longer pending.")
    if status == "succeeded":
        reservations = list(order.stock_reservations.select_for_update().order_by("product_id"))
        if not reservations or any(r.status != StockReservation.Status.ACTIVE or r.expires_at <= timezone.now() for r in reservations):
            raise PaymentError("Stock reservation is missing or expired; create a new checkout.")
        for reservation in reservations:
            consume_stock(reservation, actor=order.user)
        payment.status = Payment.Status.SUCCEEDED
        payment.gateway_payment_id = gateway_payment_id
        payment.save(update_fields=["status", "gateway_payment_id", "updated_at"])
        order.payment_reference = gateway_payment_id or payment.transaction_reference
        order.save(update_fields=["payment_reference", "updated_at"])
        change_order_status(
            order=payment.order,
            to_status=Order.Status.CONFIRMED,
            actor=payment.order.user,
            reason="Verified payment succeeded.",
        )
        issue_invoice(order, payment)
    elif status == "failed":
        payment.status = Payment.Status.FAILED
        payment.save(update_fields=["status", "updated_at"])
        for reservation in payment.order.stock_reservations.filter(
            status="active"
        ).select_for_update().order_by("product_id"):
            release_stock(reservation)
        change_order_status(
            order=payment.order,
            to_status=Order.Status.PAYMENT_FAILED,
            actor=payment.order.user,
            reason="Simulated payment failed.",
        )
    else:
        raise PaymentError("Unsupported payment status.")

    event.processed = True
    event.processed_at = timezone.now()
    event.save(update_fields=["processed", "processed_at"])
    return event


@transaction.atomic
def refund_payment(
    *,
    payment: Payment,
    refund_reference: str,
    amount: Decimal,
    actor=None,
) -> Refund:
    Order.objects.select_for_update().get(pk=payment.order_id)
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.provider != "mock":
        raise PaymentError("Use the Razorpay test dashboard for provider refunds; local simulated refunds are disabled for Razorpay.")
    existing = Refund.objects.filter(refund_reference=refund_reference).first()
    if existing:
        if existing.payment_id != payment.id or existing.amount != amount:
            raise PaymentError("Refund reference was used with different data.")
        return existing
    if payment.status != Payment.Status.SUCCEEDED:
        raise PaymentError("Only succeeded payments can be refunded.")
    if amount != payment.amount or amount <= 0:
        raise PaymentError("This simulated gateway supports full refunds only.")
    try:
        with transaction.atomic():
            refund = Refund.objects.create(
                payment=payment,
                refund_reference=refund_reference,
                amount=amount,
            )
    except IntegrityError:
        return Refund.objects.get(refund_reference=refund_reference)
    payment.status = Payment.Status.REFUNDED
    payment.save(update_fields=["status", "updated_at"])
    change_order_status(
        order=payment.order,
        to_status=Order.Status.REFUNDED,
        actor=actor or payment.order.user,
        reason="Simulated refund succeeded.",
    )
    refund.status = Refund.Status.SUCCEEDED
    refund.save(update_fields=["status", "updated_at"])
    return refund


def verify_razorpay_payment(*, payment, provider_payment_id, signature=None, webhook=False):
    if settings.PAYMENT_PROVIDER != "razorpay" or payment.provider != "razorpay":
        raise PaymentError("Razorpay payment verification is not configured for this order.")
    try:
        if not webhook and not gateway.valid_signature(payment.transaction_reference, provider_payment_id, signature or ""):
            raise PaymentError("Invalid payment signature.")
        gateway.fetch_captured(payment_id=provider_payment_id, order_id=payment.transaction_reference, amount=payment.amount)
    except gateway.GatewayError as exc:
        raise PaymentError(str(exc)) from None
    try:
        return process_payment_event(transaction_reference=payment.transaction_reference, status="succeeded",
            event_identifier=f"razorpay:{provider_payment_id}", payload={"verified_provider": "razorpay", "payment_id": provider_payment_id},
            provider="razorpay", gateway_payment_id=provider_payment_id)
    except IntegrityError:
        raise PaymentError("Provider payment reference is already recorded.") from None
