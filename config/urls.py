from django.contrib import admin
from django.http import JsonResponse
from django.db import connection, DatabaseError
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import DefaultRouter
from catalog.views import product_media
from accounts.views import CustomerManagementViewSet
from accounts.admin_management import AdministratorManagementViewSet
from accounts.mail_relay_claim import claim_mail_relay
from coupons.views import CouponManagementViewSet

admin_router = DefaultRouter()
admin_router.register("customers", CustomerManagementViewSet, basename="admin-customers")
admin_router.register("administrators", AdministratorManagementViewSet, basename="admin-administrators")
admin_router.register("coupons", CouponManagementViewSet, basename="admin-coupons")


def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError:
        return JsonResponse({"status": "unavailable"}, status=503)
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("", include("frontend.urls")),
    path("admin/", admin.site.urls),
    path("media/products/<str:filename>", product_media, name="product-media"),
    path("health/", health, name="health"),
    path("internal/mail-relay/claim/", claim_mail_relay, name="mail-relay-claim"),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger"),
    path("api/auth/", include("accounts.urls")),
    path("api/", include("catalog.urls")),
    path("api/", include("cart.urls")),
    path("api/", include("orders.urls")),
    path("api/", include("payments.urls")),
    path("api/", include("reports.urls")),
    path("api/admin/", include("inventory.urls")),
    path("api/admin/", include(admin_router.urls)),
]
