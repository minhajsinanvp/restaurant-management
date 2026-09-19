from __future__ import annotations

from rest_framework import serializers

from apps.printjobs.models import PrintAgent, PrintJob
from apps.printjobs.services import agent_is_online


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
            "queued_at",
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


class PrintAgentHeartbeatSerializer(serializers.Serializer):
    agent_id = serializers.SlugField(max_length=64)
    device_label = serializers.CharField(required=False, allow_blank=True, default="")
    transport = serializers.CharField(required=False, allow_blank=True, default="")
    os_name = serializers.CharField(required=False, allow_blank=True, default="")
    agent_version = serializers.CharField(required=False, allow_blank=True, default="")
    printer_status = serializers.CharField(required=False, allow_blank=True, default="online")
    meta = serializers.DictField(required=False)


class PrintAgentSerializer(serializers.ModelSerializer):
    is_online = serializers.SerializerMethodField()

    class Meta:
        model = PrintAgent
        fields = (
            "id",
            "agent_id",
            "device_label",
            "transport",
            "os_name",
            "agent_version",
            "printer_status",
            "meta",
            "last_seen",
            "is_online",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_is_online(self, obj: PrintAgent) -> bool:
        return agent_is_online(obj)
