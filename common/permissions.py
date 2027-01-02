from rest_framework.permissions import BasePermission


def has_commerce_role(user, *roles):
    return bool(user and user.is_authenticated and user.is_active and user.role in roles)


class IsCommerceUser(BasePermission):
    """All active supported roles, for account and role-scoped read operations."""
    def has_permission(self, request, view) -> bool:
        return has_commerce_role(request.user, "customer", "admin", "super_admin")


class IsCustomer(BasePermission):
    """Back-office accounts cannot initiate shopping or customer payment operations."""
    message = "This operation requires a customer account."

    def has_permission(self, request, view) -> bool:
        return has_commerce_role(request.user, "customer")


class IsAdminOrSuperAdmin(BasePermission):
    def has_permission(self, request, view) -> bool:
        return has_commerce_role(request.user, "admin", "super_admin")


class IsSuperAdmin(BasePermission):
    message = "This operation requires a super administrator account."

    def has_permission(self, request, view) -> bool:
        return has_commerce_role(request.user, "super_admin")


class IsOwner(BasePermission):
    def has_object_permission(self, request, view, obj) -> bool:
        return getattr(obj, "user", None) == request.user
