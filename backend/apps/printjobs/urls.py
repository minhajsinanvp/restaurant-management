from django.urls import path

from apps.printjobs import views

urlpatterns = [
    path("", views.print_job_list, name="print-jobs-list"),
    path("<uuid:job_id>/ack/", views.print_job_ack, name="print-jobs-ack"),
]
