from django.conf import settings
from django.contrib.auth import authenticate, logout
from accounts.mfa import begin_login, complete_login, clear_challenge, MFAError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_POST


def _is_administrator(user):
    return user.is_authenticated and user.is_active and user.role in {"admin", "super_admin"}


@never_cache
def customer_ui(request):
    if _is_administrator(request.user):
        return redirect("admin-ui")
    response = render(request, "frontend/customer.html", {"payment_provider": settings.PAYMENT_PROVIDER})
    response["Cache-Control"] = "no-store"
    return response


def _render_admin(request, template, context=None):
    response = render(request, template, context)
    # Same-origin form POSTs require a valid Origin; no-referrer would emit null.
    # Cross-origin navigation still receives no referrer.
    response["Referrer-Policy"] = "same-origin"
    return response


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def admin_ui(request):
    if request.method == "POST":
        if request.POST.get("stage") == "mfa":
            try:
                user = complete_login(request, request.POST.get("code", "").strip(), scope="admin")
                if _is_administrator(user):
                    return redirect("admin-ui")
                logout(request)
            except MFAError:
                pass
            return _render_admin(request, "frontend/admin_login.html", {"mfa_required": True, "mfa_error": True})
        clear_challenge(request)
        email = request.POST.get("email", "").strip().lower()
        password = request.POST.get("password", "")
        user = authenticate(request, email=email, password=password) if email and password else None
        if user is not None and _is_administrator(user):
            if begin_login(request, user, scope="admin"):
                return _render_admin(request, "frontend/admin_login.html", {"mfa_required": True})
            return redirect("admin-ui")
        # Deliberately identical for nonexistent, customer, inactive and wrong-password accounts.
        return _render_admin(request, "frontend/admin_login.html", {"login_error": True})
    if not _is_administrator(request.user):
        return _render_admin(request, "frontend/admin_login.html")
    return _render_admin(request, "frontend/admin.html", {"payment_provider": settings.PAYMENT_PROVIDER})


@never_cache
@csrf_protect
@require_POST
def admin_logout(request):
    if _is_administrator(request.user):
        logout(request)
    return redirect("customer-ui" if request.POST.get("destination") == "store" else "admin-ui")
