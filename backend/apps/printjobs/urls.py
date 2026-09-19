from django.urls import path

from apps.printjobs import views

urlpatterns = [
    path("", views.print_job_list, name="print-jobs-list"),
    path("agents/", views.print_agent_list, name="print-agents-list"),
    path("agent/heartbeat/", views.print_agent_heartbeat, name="print-agent-heartbeat"),
    path("agent/token/", views.print_agent_token, name="print-agent-token"),
    path("<uuid:job_id>/ack/", views.print_job_ack, name="print-jobs-ack"),
]
