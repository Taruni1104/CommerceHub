from django.contrib.admin import AdminSite
from django.contrib.admin.apps import AdminConfig

from common.permissions import has_commerce_role


class CommerceHubAdminSite(AdminSite):
    """Django's privileged maintenance console is not the ordinary admin workspace."""

    def has_permission(self, request):
        return super().has_permission(request) and has_commerce_role(request.user, "super_admin")


class CommerceHubAdminConfig(AdminConfig):
    default_site = "common.admin_site.CommerceHubAdminSite"
