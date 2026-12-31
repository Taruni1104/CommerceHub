from decimal import Decimal

from django.utils import timezone

from .models import Coupon, CouponUsage


class CouponValidationError(Exception):
    pass


def validate_coupon(coupon: Coupon, subtotal: Decimal) -> Coupon:
    now = timezone.now()
    if not coupon.active:
        raise CouponValidationError("Coupon is inactive.")
    if now < coupon.start_at:
        raise CouponValidationError("Coupon is not yet valid.")
    if now > coupon.expires_at:
        raise CouponValidationError("Coupon has expired.")
    if coupon.usage_limit is not None:
        usage_count = CouponUsage.objects.filter(coupon=coupon).count()
        if usage_count >= coupon.usage_limit:
            raise CouponValidationError("Coupon usage limit has been reached.")
    if subtotal < coupon.minimum_order_value:
        raise CouponValidationError(
            f"Minimum order value is {coupon.minimum_order_value}."
        )
    return coupon


def calculate_coupon_discount(coupon: Coupon, subtotal: Decimal) -> Decimal:
    if coupon.discount_type == Coupon.DiscountType.PERCENTAGE:
        discount = subtotal * coupon.discount_value / Decimal("100")
    else:
        discount = coupon.discount_value
    if coupon.maximum_discount is not None:
        discount = min(discount, coupon.maximum_discount)
    return min(discount, subtotal).quantize(Decimal("0.01"))
