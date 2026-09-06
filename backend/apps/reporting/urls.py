from django.urls import path

from apps.reporting import views

urlpatterns = [
    path("day/", views.day_report, name="reporting-day"),
]
