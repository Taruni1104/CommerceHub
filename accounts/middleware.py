"""Invalidate any session that did not complete the account's current MFA generation."""
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.utils.crypto import constant_time_compare

from .mfa import GENERATION_KEY
from .models import MultiFactorState


class MultiFactorSessionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Django's native auth form would otherwise offer a password-only path.
        if request.path_info.rstrip("/") == "/admin/login":
            return redirect("admin-ui")
        user = request.user
        if user.is_authenticated:
            generation = MultiFactorState.objects.filter(user_id=user.pk).values_list("generation", flat=True).first()
            if generation and not constant_time_compare(generation, request.session.get(GENERATION_KEY, "")):
                logout(request)
        return self.get_response(request)
