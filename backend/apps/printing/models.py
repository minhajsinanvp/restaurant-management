import uuid

from django.db import models

from apps.common.models import SoftDeleteModel
from apps.orders.models import Order
from apps.tenants.models import TenantOwnedModel


class Printer(TenantOwnedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=128)
    host = models.CharField(max_length=128, blank=True, null=True)
    port = models.IntegerField(default=9100)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class PrintJob(SoftDeleteModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="print_jobs")
    printer = models.ForeignKey(Printer, on_delete=models.SET_NULL, null=True, blank=True, related_name="jobs")
    payload = models.TextField()
    status = models.CharField(max_length=32, default="QUEUED")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"PrintJob {self.id} ({self.status})"
