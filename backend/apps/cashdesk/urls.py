from django.urls import path

from apps.cashdesk import views

urlpatterns = [
    path("sessions/current/", views.current, name="cashdesk-current"),
    path("sessions/open/", views.open_session, name="cashdesk-open"),
    path("sessions/current/movements/", views.movements, name="cashdesk-movements"),
    path("sessions/current/x-report/", views.x_report, name="cashdesk-x-report"),
    path("sessions/current/close/", views.close, name="cashdesk-close"),
    path("z-reports/", views.z_reports, name="cashdesk-z-reports"),
    path("z-reports/<uuid:report_id>/", views.z_report_detail, name="cashdesk-z-report"),
]
