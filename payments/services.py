from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.db import IntegrityError, transaction
from django.utils import timezone

from inventory.models import StockReservation
from inventory.services import consume_stock, release_stock
from orders.models import Order
from orders.services import change_order_status

from .models import Payment, PaymentEvent, Refund


class PaymentError(Exception):
    pass


@transaction.atomic
def initiate_payment(*, order: Order) -> Payment:
    order = Order.objects.select_for_update().get(pk=order.pk)
    existing = Payment.objects.filter(order=order).first()
    if existing:
        return existing
    if order.status != Order.Status.PENDING:
        raise PaymentError("Payment can only be initiated for a pending order.")
    try:
        with transaction.atomic():
            return Payment.objects.create(
                order=order,
                transaction_reference=f"SIM-{uuid4().hex[:24].upper()}",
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
) -> PaymentEvent:
    payment_id, order_id = Payment.objects.values_list("pk", "order_id").get(
        transaction_reference=transaction_reference)
    order = Order.objects.select_for_update().get(pk=order_id)
    payment = Payment.objects.select_for_update().get(pk=payment_id)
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

    if payment.status == status:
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
        payment.save(update_fields=["status", "updated_at"])
        change_order_status(
            order=payment.order,
            to_status=Order.Status.CONFIRMED,
            actor=payment.order.user,
            reason="Simulated payment succeeded.",
        )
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
