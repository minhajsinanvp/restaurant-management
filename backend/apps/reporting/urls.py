from django.urls import path

from apps.reporting import views

urlpatterns = [
    path("day/", views.day_report, name="reporting-day"),
    path("staff/", views.staff_report, name="reporting-staff"),
    path("staff/me/", views.staff_my_day, name="reporting-staff-me"),
]
