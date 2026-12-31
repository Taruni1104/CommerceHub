from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from common.exceptions import InsufficientStockError

from .models import Inventory, InventoryMovement, StockReservation


@transaction.atomic
def reserve_stock(
    *,
    product,
    quantity: int,
    reservation_key: str,
    user=None,
    order=None,
    expires_in=timedelta(minutes=15),
) -> StockReservation:
    if quantity <= 0:
        raise ValueError("Quantity must be positive.")
    if not reservation_key:
        raise ValueError("A reservation key is required.")

    existing = StockReservation.objects.filter(reservation_key=reservation_key).first()
    if existing:
        if (existing.product_id != product.pk or existing.quantity != quantity
                or existing.user_id != getattr(user, "pk", None)
                or existing.order_id != getattr(order, "pk", None)):
            raise ValueError("Reservation key was already used for a different reservation.")
        return existing

    try:
        try:
            inventory = (
                Inventory.objects.select_for_update(of=("self",))
                .select_related("product")
                .get(product=product)
            )
        except Inventory.DoesNotExist:
            inventory, _ = Inventory.objects.get_or_create(product=product)
            inventory = (
                Inventory.objects.select_for_update(of=("self",))
                .select_related("product")
                .get(pk=inventory.pk)
            )
    except Inventory.DoesNotExist:
        inventory, _ = Inventory.objects.get_or_create(product=product)
        inventory = (
            Inventory.objects.select_for_update(of=("self",))
            .select_related("product")
            .get(pk=inventory.pk)
        )
    if inventory.available < quantity:
        raise InsufficientStockError(
            f"Insufficient stock for {product.sku}. "
            f"Available: {inventory.available}, requested: {quantity}."
        )

    try:
        with transaction.atomic():
            reservation = StockReservation.objects.create(
                product=product,
                user=user,
                order=order,
                reservation_key=reservation_key,
                quantity=quantity,
                expires_at=timezone.now() + expires_in,
            )
    except IntegrityError:
        existing = StockReservation.objects.get(reservation_key=reservation_key)
        if (existing.product_id != product.pk or existing.quantity != quantity
                or existing.user_id != getattr(user, "pk", None)
                or existing.order_id != getattr(order, "pk", None)):
            raise ValueError("Reservation key was already used for a different reservation.")
        return existing
    Inventory.objects.filter(pk=inventory.pk).update(reserved=F("reserved") + quantity)
    return reservation


@transaction.atomic
def release_stock(reservation: StockReservation) -> bool:
    locked = (
        StockReservation.objects.select_for_update(of=("self",))
        .select_related("product")
        .get(pk=reservation.pk)
    )
    if locked.status != StockReservation.Status.ACTIVE:
        return False

    inventory = Inventory.objects.select_for_update().get(product=locked.product)
    Inventory.objects.filter(pk=inventory.pk).update(
        reserved=F("reserved") - locked.quantity
    )
    locked.status = StockReservation.Status.RELEASED
    locked.released_at = timezone.now()
    locked.save(update_fields=["status", "released_at"])
    return True


@transaction.atomic
def consume_stock(reservation: StockReservation, *, actor) -> bool:
    locked = StockReservation.objects.select_for_update().get(pk=reservation.pk)
    if locked.status == StockReservation.Status.CONSUMED:
        return False
    if locked.status != StockReservation.Status.ACTIVE:
        raise InsufficientStockError("Reservation is no longer active.")
    inventory = Inventory.objects.select_for_update().get(product_id=locked.product_id)
    previous = inventory.on_hand
    inventory.on_hand -= locked.quantity
    inventory.reserved -= locked.quantity
    inventory.save(update_fields=["on_hand", "reserved", "updated_at"])
    locked.status = StockReservation.Status.CONSUMED
    locked.save(update_fields=["status"])
    InventoryMovement.objects.create(
        inventory=inventory, actor=actor, quantity_change=-locked.quantity,
        previous_on_hand=previous, resulting_on_hand=inventory.on_hand,
        reason="Stock consumed by successful simulated payment."
    )
    return True


@transaction.atomic
def expire_stock_reservations(now=None) -> int:
    now = now or timezone.now()
    expired = 0
    from orders.models import Order
    from orders.services import change_order_status
    candidates = list(StockReservation.objects.filter(
        status=StockReservation.Status.ACTIVE, expires_at__lte=now
    ).values_list("pk", "order_id").order_by("order_id", "pk"))
    for pk, order_id in candidates:
        # Order -> reservation -> inventory is shared with payment and cancellation.
        order = Order.objects.select_for_update().get(pk=order_id) if order_id else None
        reservation = StockReservation.objects.select_for_update().get(pk=pk)
        if reservation.status != StockReservation.Status.ACTIVE or reservation.expires_at > now:
            continue
        if order and order.status not in {Order.Status.PENDING, Order.Status.PAYMENT_FAILED}:
            # Do not return stock tied to a confirmed/paid historical order.
            continue
        inventory = Inventory.objects.select_for_update().get(product_id=reservation.product_id)
        Inventory.objects.filter(pk=inventory.pk).update(
            reserved=F("reserved") - reservation.quantity
        )
        reservation.status = StockReservation.Status.EXPIRED
        reservation.released_at = now
        reservation.save(update_fields=["status", "released_at"])
        expired += 1
        if order and order.status == Order.Status.PENDING:
            from payments.models import Payment
            Payment.objects.filter(order=order, status=Payment.Status.PENDING).update(status=Payment.Status.FAILED, updated_at=timezone.now())
            change_order_status(order=order, to_status=Order.Status.PAYMENT_FAILED, actor=order.user, reason="Stock reservation expired.")
            # Expire the complete order reservation group, not just one line.
            for other in order.stock_reservations.filter(status=StockReservation.Status.ACTIVE).order_by("product_id"):
                if release_stock(other):
                    expired += 1
    return expired


@transaction.atomic
def adjust_stock(
    *,
    product,
    quantity_change: int,
    reason: str,
    actor,
) -> Inventory:
    if quantity_change == 0:
        raise ValueError("Quantity change cannot be zero.")
    if not reason.strip():
        raise ValueError("A reason is required.")

    try:
        inventory = (
            Inventory.objects.select_for_update(of=("self",))
            .select_related("product")
            .get(product=product)
        )
    except Inventory.DoesNotExist:
        inventory, _ = Inventory.objects.get_or_create(product=product)
        inventory = (
            Inventory.objects.select_for_update(of=("self",))
            .select_related("product")
            .get(pk=inventory.pk)
        )
    resulting_on_hand = inventory.on_hand + quantity_change
    if resulting_on_hand < 0:
        raise ValueError("Stock adjustment would make on-hand stock negative.")
    if resulting_on_hand < inventory.reserved:
        raise ValueError("Stock adjustment would make reserved stock exceed on-hand stock.")

    previous_on_hand = inventory.on_hand
    inventory.on_hand = resulting_on_hand
    inventory.save(update_fields=["on_hand", "updated_at"])
    InventoryMovement.objects.create(
        inventory=inventory,
        actor=actor,
        quantity_change=quantity_change,
        previous_on_hand=previous_on_hand,
        resulting_on_hand=resulting_on_hand,
        reason=reason.strip(),
    )
    return inventory
