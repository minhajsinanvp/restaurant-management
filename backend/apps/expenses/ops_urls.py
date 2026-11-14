from django.urls import path

from apps.expenses import ops_views

urlpatterns = [
    path("", ops_views.ops_tenant_expenses, name="ops-tenant-expenses"),
]
