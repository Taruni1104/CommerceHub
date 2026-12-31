from django.db import transaction
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import OpenApiTypes, extend_schema

from coupons.models import Coupon
from coupons.services import CouponValidationError, validate_coupon

from .models import Cart, CartItem
from .serializers import (
    AddCartItemSerializer,
    CartSerializer,
    CouponApplySerializer,
    UpdateCartItemSerializer,
)
from .services import (
    CartValidationError,
    add_cart_item,
    calculate_cart,
    get_or_create_cart,
    update_cart_item,
)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class CartView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        cart = get_or_create_cart(request.user)
        try:
            calculation = calculate_cart(cart)
        except CartValidationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        data = CartSerializer(cart).data
        data.update(calculation)
        return Response(data)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class CartItemCollectionView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=AddCartItemSerializer, responses={201: CartSerializer})
    def post(self, request):
        serializer = AddCartItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            item = add_cart_item(
                user=request.user,
                product=serializer.validated_data["product"],
                quantity=serializer.validated_data["quantity"],
            )
        except CartValidationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(CartSerializer(get_or_create_cart(request.user)).data, status=status.HTTP_201_CREATED)



@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class CartItemDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=UpdateCartItemSerializer, responses={200: CartSerializer})
    def patch(self, request, item_id):
        serializer = UpdateCartItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            item = CartItem.objects.select_related(
                "cart",
                "product",
                "product__inventory",
            ).get(pk=item_id, cart__user=request.user)
            update_cart_item(item=item, quantity=serializer.validated_data["quantity"])
        except CartItem.DoesNotExist:
            return Response({"detail": "Cart item not found."}, status=status.HTTP_404_NOT_FOUND)
        except CartValidationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(CartSerializer(get_or_create_cart(request.user)).data)

    @transaction.atomic
    def delete(self, request, item_id):
        cart = get_or_create_cart(request.user)
        Cart.objects.select_for_update().get(pk=cart.pk)
        deleted, _ = CartItem.objects.filter(
            pk=item_id,
            cart__user=request.user,
        ).delete()
        if not deleted:
            return Response({"detail": "Cart item not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class ApplyCouponView(APIView):
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request):
        serializer = CouponApplySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cart = get_or_create_cart(request.user)
        cart = Cart.objects.select_for_update().get(pk=cart.pk)
        try:
            calculation = calculate_cart(cart, ignore_coupon=True)
            coupon = Coupon.objects.get(code__iexact=serializer.validated_data["code"])
            validate_coupon(coupon, calculation["subtotal"])
        except Coupon.DoesNotExist:
            return Response({"detail": "Coupon not found."}, status=status.HTTP_404_NOT_FOUND)
        except (CouponValidationError, CartValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        cart.coupon = coupon
        cart.save(update_fields=["coupon", "updated_at"])
        data = CartSerializer(cart).data
        data.update(calculate_cart(cart))
        return Response(data)

    @transaction.atomic
    def delete(self, request):
        cart = get_or_create_cart(request.user)
        cart = Cart.objects.select_for_update().get(pk=cart.pk)
        cart.coupon = None
        cart.save(update_fields=["coupon", "updated_at"])
        data = CartSerializer(cart).data
        data.update(calculate_cart(cart))
        return Response(data)
