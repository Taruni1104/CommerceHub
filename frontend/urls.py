from django.urls import path

from .views import admin_ui, customer_ui

urlpatterns = [
    path("", customer_ui, name="customer-ui"),
    path("admin-ui/", admin_ui, name="admin-ui"),
]
