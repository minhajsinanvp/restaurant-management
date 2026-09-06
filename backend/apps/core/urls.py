from django.urls import path

from apps.core import views

urlpatterns = [
    path("tenant/me/", views.me_tenant, name="tenant-me"),
    path("features/probe/", views.FeatureProbeView.as_view(), name="feature-probe"),
]
