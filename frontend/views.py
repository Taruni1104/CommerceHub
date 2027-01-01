from django.shortcuts import render
from django.conf import settings


def customer_ui(request):
    response = render(request, "frontend/customer.html", {"payment_provider": settings.PAYMENT_PROVIDER})
    response["Cache-Control"] = "no-store"
    return response


def admin_ui(request):
    return render(request, "frontend/admin.html", {"payment_provider": settings.PAYMENT_PROVIDER})
