from django.urls import path

from dashboard.views import DashboardView

from .views import CustomerReportView, OrderCSVView, ReportView

urlpatterns = [
    path("admin/dashboard/", DashboardView.as_view(), name="dashboard"),
    path("admin/reports/<str:report>/", ReportView.as_view(), name="report"),
    path("admin/reports/customers/<int:customer_id>/", CustomerReportView.as_view(), name="customer-report"),
    path("admin/reports/orders/csv/", OrderCSVView.as_view(), name="orders-csv"),
]
