from django.urls import path

from apps.printjobs import views

urlpatterns = [
    path("", views.print_job_list, name="print-jobs-list"),
    path("settings/", views.print_settings, name="print-settings"),
    path("agents/", views.print_agent_list, name="print-agents-list"),
    path("agents/<uuid:agent_pk>/", views.print_agent_detail, name="print-agent-detail"),
    path("agent/heartbeat/", views.print_agent_heartbeat, name="print-agent-heartbeat"),
    path("stations/", views.print_station_list, name="print-stations-list"),
    path("stations/<uuid:station_id>/", views.print_station_detail, name="print-station-detail"),
    path("drawer/open/", views.cash_drawer_open, name="print-drawer-open"),
    path("retry/", views.print_job_retry_bulk, name="print-jobs-retry-bulk"),
    path("<uuid:job_id>/ack/", views.print_job_ack, name="print-jobs-ack"),
    path("<uuid:job_id>/retry/", views.print_job_retry, name="print-jobs-retry"),
]
