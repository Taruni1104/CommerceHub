from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.db import IntegrityError, transaction
from django.utils import timezone

from inventory.services import release_stock
from orders.models import Order
from orders.services import change_order_status

from .models import Payment, PaymentEvent, Refund


class PaymentError(Exception):
    pass


@transaction.atomic
def initiate_payment(*, order: Order) -> Payment:
    existing = Payment.objects.filter(order=order).first()
    if existing:
        return existing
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
    payment = Payment.objects.select_for_update().get(
        transaction_reference=transaction_reference
    )
    event = PaymentEvent.objects.select_for_update().filter(
        event_identifier=event_identifier
    ).first()
    if event:
        if event.processed:
            return event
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
                return event

    event.payment = payment
    event.payload = payload
    event.save(update_fields=["payment", "payload"])

    if status == "succeeded":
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
        ).select_for_update():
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
    payment = (
        Payment.objects.select_for_update()
        .select_related("order")
        .get(pk=payment.pk)
    )
    existing = Refund.objects.filter(refund_reference=refund_reference).first()
    if existing:
        return existing
    if payment.status != Payment.Status.SUCCEEDED:
        raise PaymentError("Only succeeded payments can be refunded.")
    if amount <= 0 or amount > payment.amount:
        raise PaymentError("Refund amount must be positive and cannot exceed payment.")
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
