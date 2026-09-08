from __future__ import annotations

from rest_framework import serializers

from apps.printjobs.models import PrintJob


class PrintJobSerializer(serializers.ModelSerializer):
    class Meta:
        model = PrintJob
        fields = (
            "id",
            "kind",
            "status",
            "payload",
            "invoice",
            "order",
            "client_uuid",
            "device_label",
            "error_message",
            "printed_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class PrintJobAckSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=[
            PrintJob.Status.PRINTING,
            PrintJob.Status.PRINTED,
            PrintJob.Status.FAILED,
            PrintJob.Status.CANCELLED,
        ]
    )
    error_message = serializers.CharField(required=False, allow_blank=True, default="")
    device_label = serializers.CharField(required=False, allow_blank=True, default="")
