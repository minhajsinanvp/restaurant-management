from __future__ import annotations

from rest_framework import serializers

from apps.printjobs.models import PrintAgent, PrintJob, PrintStation
from apps.printjobs.services import (
    PRINTER_ONLINE,
    agent_is_online,
    agent_printer_error,
    effective_stations,
    normalize_printer_status,
)


class PrintJobSerializer(serializers.ModelSerializer):
    """``backup_job`` (§ 4. Backup printer): the copy queued on the backup printer, from
    ``context["backup_jobs"]`` (``printer_health.backup_job_refs``) — null when none or
    not looked up. ``payload.logo.url`` is made absolute when the request is in context."""

    station_code = serializers.SerializerMethodField()
    station_name = serializers.SerializerMethodField()
    backup_job = serializers.SerializerMethodField()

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
            "station",
            "station_code",
            "station_name",
            "claimed_at",
            "claimed_by",
            "paper_used_mm",
            "backup_of",
            "backup_job",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_backup_job(self, obj: PrintJob):
        return (self.context.get("backup_jobs") or {}).get(obj.id)

    def to_representation(self, obj):
        data = super().to_representation(obj)
        request = self.context.get("request")
        payload = data.get("payload")
        logo = payload.get("logo") if isinstance(payload, dict) else None
        if request is not None and isinstance(logo, dict) and str(logo.get("url") or "").startswith("/"):
            data["payload"] = {**payload, "logo": {**logo, "url": request.build_absolute_uri(logo["url"])}}
        return data

    def get_station_code(self, obj: PrintJob) -> str:
        return obj.station.code if obj.station_id and obj.station else ""

    def get_station_name(self, obj: PrintJob) -> str:
        return obj.station.name if obj.station_id and obj.station else ""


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
    # Agent 1.2.6: the slip's length (feeds the roll counter); 1.2.7: which route printed it.
    paper_used_mm = serializers.IntegerField(
        required=False, allow_null=True, min_value=0, max_value=100_000
    )
    route = serializers.ChoiceField(choices=["main", "backup"], required=False, allow_null=True)


class _PrinterStatusField(serializers.Field):
    """Never rejects a heartbeat: anything → online | offline | unknown (§ Printer status)."""

    def to_internal_value(self, data):
        return normalize_printer_status(data)

    def to_representation(self, value):
        return value


class PrintAgentHeartbeatSerializer(serializers.Serializer):
    agent_id = serializers.SlugField(max_length=64)
    device_label = serializers.CharField(required=False, allow_blank=True, default="")
    transport = serializers.CharField(required=False, allow_blank=True, default="")
    os_name = serializers.CharField(required=False, allow_blank=True, default="")
    agent_version = serializers.CharField(required=False, allow_blank=True, default="")
    printer_status = _PrinterStatusField(required=False, allow_null=True, default=PRINTER_ONLINE)
    meta = serializers.DictField(required=False)
    # Agent >= 0.4.0: station codes from config.yaml + optional branch code
    stations = serializers.ListField(
        child=serializers.CharField(max_length=32, allow_blank=True),
        required=False,
        max_length=20,
    )
    branch = serializers.CharField(required=False, allow_blank=True, max_length=64)


class PrintAgentLogUploadSerializer(serializers.Serializer):
    """``POST agent/log/`` (print-jobs.md § Print app log). ``reason`` outside the list →
    ``requested``; long text is cut by the service (keeps the end), never rejected."""

    agent_id = serializers.CharField(max_length=64)
    reason = serializers.CharField(required=False, allow_blank=True, allow_null=True, default="")
    text = serializers.CharField(
        required=False, allow_blank=True, default="", trim_whitespace=False
    )
    agent_version = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, default="", max_length=64
    )


class _StationRefSerializer(serializers.ModelSerializer):
    branch_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = PrintStation
        # Role flags let Admin → Printer say "Prints: Bills, KOT, KOT: Bar" (§ Printer map).
        fields = ("id", "code", "name", "branch_id", "is_receipt", "is_default_kitchen", "is_supplier")
        read_only_fields = fields


class PrintAgentSerializer(serializers.ModelSerializer):
    is_online = serializers.SerializerMethodField()
    printer_online = serializers.SerializerMethodField()
    printer_error = serializers.SerializerMethodField()
    station_ids = serializers.SerializerMethodField()
    stations = serializers.SerializerMethodField()
    routing = serializers.SerializerMethodField()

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
            "last_poll_at",
            "is_online",
            "printer_online",
            "printer_error",
            "station_ids",
            "stations",
            "declared_stations",
            "branch_code",
            "routing",
            "prints_nothing",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_is_online(self, obj: PrintAgent) -> bool:
        return agent_is_online(obj)

    def get_printer_online(self, obj: PrintAgent) -> bool:
        # App up AND its last printer check succeeded (agents < 0.6.0 always say online).
        return agent_is_online(obj) and obj.printer_status == PRINTER_ONLINE

    def get_printer_error(self, obj: PrintAgent) -> str:
        return agent_printer_error(obj)

    def get_station_ids(self, obj: PrintAgent) -> list[str]:
        return [str(s.id) for s in obj.stations.all()]

    def _effective(self, obj: PrintAgent):
        cache = self.context.setdefault("_effective", {})
        if obj.pk not in cache:
            cache[obj.pk] = effective_stations(obj)
        return cache[obj.pk]

    def get_stations(self, obj: PrintAgent) -> list[dict]:
        return _StationRefSerializer(self._effective(obj), many=True).data

    def get_routing(self, obj: PrintAgent) -> str:
        # none = superadmin ticked nothing; all = catch-all (never set up).
        if obj.prints_nothing:
            return "none"
        return "stations" if self._effective(obj) else "all"


class PrintStationSerializer(serializers.ModelSerializer):
    branch_id = serializers.UUIDField(read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    agent_ids = serializers.SerializerMethodField()

    class Meta:
        model = PrintStation
        fields = (
            "id",
            "branch_id",
            "branch_name",
            "code",
            "name",
            "is_default_kitchen",
            "is_receipt",
            "is_supplier",
            "sort_order",
            "agent_ids",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_agent_ids(self, obj: PrintStation) -> list[str]:
        return [str(a.id) for a in obj.agents.all()]


class DrawerOpenSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=120)
    branch_id = serializers.UUIDField(required=False, allow_null=True, default=None)

    def validate_reason(self, value: str) -> str:
        value = (value or "").strip()
        if len(value) < 3:
            raise serializers.ValidationError("A reason (min 3 characters) is required.")
        return value


class PrinterMapAgentSerializer(serializers.ModelSerializer):
    """Presence half of a ``PrinterMapRow`` (print-jobs.md § Printer map); the ticks come
    from ``apps.printjobs.printer_map``."""

    is_online = serializers.SerializerMethodField()
    printer_online = serializers.SerializerMethodField()
    printer_error = serializers.SerializerMethodField()

    class Meta:
        model = PrintAgent
        fields = (
            "id",
            "agent_id",
            "device_label",
            "transport",
            "os_name",
            "agent_version",
            "is_online",
            "printer_status",
            "printer_online",
            "printer_error",
            "last_seen",
            "last_poll_at",
            "meta",
        )
        read_only_fields = fields

    def get_is_online(self, obj: PrintAgent) -> bool:
        return agent_is_online(obj)

    def get_printer_online(self, obj: PrintAgent) -> bool:
        return agent_is_online(obj) and obj.printer_status == PRINTER_ONLINE

    def get_printer_error(self, obj: PrintAgent) -> str:
        return agent_printer_error(obj)
