from decimal import Decimal
from hashlib import sha256
from uuid import uuid4

from django.db import IntegrityError, transaction

from accounts.models import UserAddress
from cart.models import Cart, CartItem
from cart.services import calculate_cart
from coupons.models import Coupon, CouponUsage
from inventory.services import reserve_stock

from .models import Order, OrderItem, OrderStatusHistory


class CheckoutError(Exception):
    pass


class CheckoutIdempotencyError(CheckoutError):
    pass


VALID_TRANSITIONS = {
    Order.Status.PENDING: {
        Order.Status.CONFIRMED,
        Order.Status.PAYMENT_FAILED,
        Order.Status.CANCELLED,
    },
    Order.Status.CONFIRMED: {
        Order.Status.PROCESSING,
        Order.Status.PAYMENT_FAILED,
        Order.Status.CANCELLED,
        Order.Status.REFUNDED,
    },
    Order.Status.PROCESSING: {
        Order.Status.SHIPPED,
        Order.Status.CANCELLED,
        Order.Status.REFUNDED,
    },
    Order.Status.SHIPPED: {
        Order.Status.DELIVERED,
        Order.Status.REFUNDED,
    },
    Order.Status.DELIVERED: {Order.Status.REFUNDED},
    Order.Status.PAYMENT_FAILED: {
        Order.Status.PENDING,
        Order.Status.CANCELLED,
    },
    Order.Status.CANCELLED: set(),
    Order.Status.REFUNDED: set(),
}


def address_snapshot(address: UserAddress) -> dict:
    return {
        "label": address.label,
        "line1": address.line1,
        "line2": address.line2,
        "city": address.city,
        "state": address.state,
        "postal_code": address.postal_code,
        "country": address.country,
    }


@transaction.atomic
def checkout(
    *,
    user,
    idempotency_key: str,
    billing_address: UserAddress,
    shipping_address: UserAddress,
) -> Order:
    if not idempotency_key:
        raise CheckoutError("An idempotency key is required.")
    if billing_address.user_id != user.id or shipping_address.user_id != user.id:
        raise CheckoutError("Addresses must belong to the current user.")

    cart, _ = Cart.objects.get_or_create(user=user)
    cart = Cart.objects.select_for_update().get(pk=cart.pk)
    existing = Order.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        if existing.user_id != user.id:
            raise CheckoutIdempotencyError(
                "Idempotency key was already used by another customer."
            )
        return existing

    # Serialize the final coupon availability check across customers.
    if cart.coupon_id:
        cart.coupon = Coupon.objects.select_for_update().get(pk=cart.coupon_id)
    # Lock products in a deterministic order; use server-side prices under lock.
    from catalog.models import Product
    product_ids = CartItem.objects.filter(cart=cart).values_list("product_id", flat=True)
    list(Product.objects.select_for_update().filter(pk__in=product_ids).order_by("pk"))
    calculation = calculate_cart(cart)
    items = list(
        CartItem.objects.filter(cart=cart)
        .select_related("product", "product__inventory")
        .order_by("id")
    )
    if not items:
        raise CheckoutError("Cart is empty.")

    order_number = f"CH-{uuid4().hex[:20].upper()}"
    try:
        with transaction.atomic():
            order = Order.objects.create(
                user=user,
                order_number=order_number,
                idempotency_key=idempotency_key,
                total=calculation["total"],
                discount_amount=calculation["discount"],
                billing_address_snapshot=address_snapshot(billing_address),
                shipping_address_snapshot=address_snapshot(shipping_address),
            )
            for item in sorted(items, key=lambda item: item.product_id):
                reserve_stock(
                    product=item.product,
                    quantity=item.quantity,
                    reservation_key=sha256(f"{idempotency_key}:item:{item.id}".encode()).hexdigest(),
                    user=user,
                    order=order,
                )

            subtotal = calculation["subtotal"]
            remaining_discount = calculation["discount"]
            for index, item in enumerate(items):
                line_total = item.product.price * item.quantity
                if subtotal == 0:
                    item_discount = Decimal("0.00")
                elif index == len(items) - 1:
                    item_discount = remaining_discount
                else:
                    item_discount = (
                        calculation["discount"] * line_total / subtotal
                    ).quantize(Decimal("0.01"))
                    remaining_discount -= item_discount
                OrderItem.objects.create(
                    order=order,
                    product=item.product,
                    product_name_snapshot=item.product.name,
                    sku_snapshot=item.product.sku,
                    unit_price_snapshot=item.product.price,
                    quantity=item.quantity,
                    discount_snapshot=item_discount,
                    final_total_snapshot=line_total - item_discount,
                )
            if cart.coupon:
                CouponUsage.objects.create(
                    coupon=cart.coupon,
                    user=user,
                    order=order,
                )
            CartItem.objects.filter(cart=cart).delete()
            cart.coupon = None
            cart.save(update_fields=["coupon", "updated_at"])
            OrderStatusHistory.objects.create(
                order=order,
                from_status=Order.Status.PENDING,
                to_status=Order.Status.PENDING,
                changed_by=user,
                reason="Checkout created pending order.",
            )
    except IntegrityError:
        existing = Order.objects.filter(idempotency_key=idempotency_key).first()
        if existing and existing.user_id == user.id:
            return existing
        raise CheckoutIdempotencyError(
            "Idempotency key was already used by another customer."
        )
    return order


@transaction.atomic
def change_order_status(
    *,
    order: Order,
    to_status: str,
    actor,
    reason: str,
) -> Order:
    locked = Order.objects.select_for_update().get(pk=order.pk)
    if locked.status == to_status:
        return locked
    if to_status not in VALID_TRANSITIONS.get(locked.status, set()):
        raise CheckoutError(
            f"Invalid transition from {locked.status} to {to_status}."
        )
    from_status = locked.status
    locked.status = to_status
    locked.save(update_fields=["status", "updated_at"])
    OrderStatusHistory.objects.create(
        order=locked,
        from_status=from_status,
        to_status=to_status,
        changed_by=actor,
        reason=reason,
    )
    return locked


@transaction.atomic
def cancel_order(*, order: Order, actor) -> Order:
    locked = Order.objects.select_for_update().get(pk=order.pk)
    if locked.status == Order.Status.CANCELLED:
        return locked
    from payments.models import Payment
    if Payment.objects.filter(order=locked, status=Payment.Status.SUCCEEDED).exists():
        raise CheckoutError("Paid orders require an administrator refund.")
    customer = actor.role == "customer"
    if customer and locked.status not in {
        Order.Status.PENDING,
        Order.Status.CONFIRMED,
        Order.Status.PROCESSING,
    }:
        raise CheckoutError("Customer cancellation is not allowed after dispatch.")
    if not customer and locked.status in {
        Order.Status.DELIVERED,
        Order.Status.CANCELLED,
        Order.Status.REFUNDED,
    }:
        raise CheckoutError("This order cannot be cancelled.")
    for reservation in locked.stock_reservations.filter(
        status="active"
    ).select_for_update().order_by("product_id"):
        from inventory.services import release_stock

        release_stock(reservation)
    return change_order_status(
        order=locked,
        to_status=Order.Status.CANCELLED,
        actor=actor,
        reason="Order cancelled.",
    )
