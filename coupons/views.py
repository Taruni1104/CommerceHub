from django.db import transaction
from rest_framework import filters, mixins, viewsets
from common.permissions import IsAdminOrSuperAdmin
from .models import Coupon
from .serializers import CouponManagementSerializer


class CouponManagementViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin,
                              mixins.CreateModelMixin, mixins.UpdateModelMixin,
                              viewsets.GenericViewSet):
    permission_classes = [IsAdminOrSuperAdmin]
    serializer_class = CouponManagementSerializer
    queryset = Coupon.objects.order_by("id")
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["code"]
    ordering_fields = ["id", "expires_at", "active"]
    http_method_names = ["get", "post", "patch", "head", "options"]

    @transaction.atomic
    def partial_update(self, request, *args, **kwargs):
        self.queryset = Coupon.objects.select_for_update().order_by("id")
        return super().partial_update(request, *args, **kwargs)
