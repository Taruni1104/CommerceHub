from decimal import Decimal

from django.db import transaction

from coupons.services import (
    CouponValidationError,
    calculate_coupon_discount,
    validate_coupon,
)

from .models import Cart, CartItem


class CartValidationError(Exception):
    pass


def get_or_create_cart(user) -> Cart:
    cart, _ = Cart.objects.get_or_create(user=user)
    return cart


@transaction.atomic
def add_cart_item(*, user, product, quantity: int) -> CartItem:
    if quantity <= 0:
        raise CartValidationError("Quantity must be positive.")
    if not product.active:
        raise CartValidationError("Product is inactive.")
    if not hasattr(product, "inventory"):
        raise CartValidationError("Product has no inventory record.")
    if product.inventory.available < quantity:
        raise CartValidationError(
            f"Insufficient stock. Available: {product.inventory.available}."
        )
    cart = get_or_create_cart(user)
    cart = Cart.objects.select_for_update().get(pk=cart.pk)
    item, created = CartItem.objects.get_or_create(
        cart=cart,
        product=product,
        defaults={"quantity": quantity},
    )
    if not created:
        item.quantity += quantity
        if product.inventory.available < item.quantity:
            raise CartValidationError(
                f"Insufficient stock. Available: {product.inventory.available}."
            )
        item.save(update_fields=["quantity", "updated_at"])
    return item


@transaction.atomic
def update_cart_item(*, item: CartItem, quantity: int) -> CartItem:
    Cart.objects.select_for_update().get(pk=item.cart_id)
    try:
        item = CartItem.objects.select_related("product", "product__inventory").get(pk=item.pk)
    except CartItem.DoesNotExist as exc:
        raise CartValidationError("Cart item no longer exists.") from exc
    if quantity <= 0:
        raise CartValidationError("Quantity must be positive.")
    if not item.product.active:
        raise CartValidationError("Product is inactive.")
    if item.product.inventory.available < quantity:
        raise CartValidationError(
            f"Insufficient stock. Available: {item.product.inventory.available}."
        )
    item.quantity = quantity
    item.save(update_fields=["quantity", "updated_at"])
    return item


def calculate_cart(cart: Cart, ignore_coupon: bool = False) -> dict:
    subtotal = Decimal("0.00")
    items = (
        CartItem.objects.filter(cart=cart)
        .select_related("product", "product__inventory")
        .order_by("id")
    )
    for item in items:
        if not item.product.active:
            raise CartValidationError(f"Product {item.product.sku} is inactive.")
        if not hasattr(item.product, "inventory"):
            raise CartValidationError(f"Product {item.product.sku} has no inventory.")
        if item.product.inventory.available < item.quantity:
            raise CartValidationError(
                f"Insufficient stock for {item.product.sku}. "
                f"Available: {item.product.inventory.available}."
            )
        subtotal += item.product.price * item.quantity

    discount = Decimal("0.00")
    coupon = None if ignore_coupon else cart.coupon
    if coupon:
        try:
            validate_coupon(coupon, subtotal)
            discount = calculate_coupon_discount(coupon, subtotal)
        except CouponValidationError as exc:
            raise CartValidationError(str(exc)) from exc
    return {
        "subtotal": subtotal.quantize(Decimal("0.01")),
        "discount": discount,
        "tax": Decimal("0.00"),
        "shipping": Decimal("0.00"),
        "total": (subtotal - discount).quantize(Decimal("0.01")),
        "coupon": coupon.code if coupon else None,
    }
