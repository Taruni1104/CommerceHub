from django.shortcuts import render


def customer_ui(request):
    return render(request, "frontend/customer.html")


def admin_ui(request):
    return render(request, "frontend/admin.html")
