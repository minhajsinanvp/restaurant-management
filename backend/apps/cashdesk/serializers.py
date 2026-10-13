from __future__ import annotations

from rest_framework import serializers

from apps.cashdesk.models import CashMovement, CashSession, ZReport


class OpenSessionSerializer(serializers.Serializer):
    opening_float = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0)
    terminal_label = serializers.CharField(required=False, allow_blank=True, max_length=64)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=500)


class MovementCreateSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=CashMovement.Kind.choices)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    reason = serializers.CharField(min_length=3, max_length=255)


class CloseSessionSerializer(serializers.Serializer):
    counted_cash = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0)
    denominations = serializers.DictField(child=serializers.IntegerField(min_value=0), required=False)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=500)
    force = serializers.BooleanField(required=False, default=False)
    force_reason = serializers.CharField(required=False, allow_blank=True, max_length=255)


def _name(user) -> str:
    return user.login_name if user else ""


class CashMovementSerializer(serializers.ModelSerializer):
    created_by = serializers.SerializerMethodField()

    class Meta:
        model = CashMovement
        fields = ("id", "kind", "amount", "reason", "created_by", "created_at")

    def get_created_by(self, obj) -> str:
        return _name(obj.created_by)


class CashSessionSerializer(serializers.ModelSerializer):
    """Open session view. Expected cash / variance only after close (blind count)."""

    opened_by = serializers.SerializerMethodField()
    closed_by = serializers.SerializerMethodField()
    variance_approved_by = serializers.SerializerMethodField()
    movements = CashMovementSerializer(many=True, read_only=True)
    branch = serializers.SerializerMethodField()
    z_report_id = serializers.SerializerMethodField()

    class Meta:
        model = CashSession
        fields = (
            "id", "branch", "terminal_label", "business_date", "status", "currency_code",
            "opened_by", "opened_at", "opening_float", "closed_by", "closed_at",
            "counted_cash", "denominations", "expected_cash", "variance",
            "variance_approved_by", "force_closed", "force_close_reason", "notes",
            "movements", "z_report_id",
        )

    def get_opened_by(self, obj) -> str:
        return _name(obj.opened_by)

    def get_closed_by(self, obj) -> str:
        return _name(obj.closed_by)

    def get_variance_approved_by(self, obj) -> str:
        return _name(obj.variance_approved_by)

    def get_branch(self, obj) -> dict:
        return {"id": str(obj.branch_id), "code": obj.branch.code, "name": obj.branch.name}

    def get_z_report_id(self, obj):
        z = getattr(obj, "z_report", None) if obj.status == CashSession.Status.CLOSED else None
        return str(z.id) if z else None


class ZReportListSerializer(serializers.ModelSerializer):
    branch = serializers.SerializerMethodField()
    currency_code = serializers.SerializerMethodField()
    summary = serializers.SerializerMethodField()

    class Meta:
        model = ZReport
        fields = ("id", "number", "business_date", "branch", "currency_code", "created_at", "summary")

    def get_currency_code(self, obj) -> str:
        """Frozen in the snapshot; falls back to the session's currency for old rows."""
        snap = obj.snapshot or {}
        code = snap.get("currency_code")
        if not code:
            session = getattr(obj, "session", None)
            code = getattr(session, "currency_code", "") or "INR"
        return code

    def get_branch(self, obj) -> dict:
        return {"id": str(obj.branch_id), "code": obj.branch.code, "name": obj.branch.name}

    def get_summary(self, obj) -> dict:
        snap = obj.snapshot or {}
        close = snap.get("close", {})
        return {
            "net_sales": snap.get("sales", {}).get("net_sales", "0.00"),
            "bills": snap.get("sales", {}).get("bills", 0),
            "expected_cash": close.get("expected_cash", "0.00"),
            "counted_cash": close.get("counted_cash", "0.00"),
            "variance": close.get("variance", "0.00"),
            "closed_by": close.get("closed_by", ""),
            "force_closed": close.get("force_closed", False),
        }


class ZReportSerializer(ZReportListSerializer):
    class Meta(ZReportListSerializer.Meta):
        fields = (*ZReportListSerializer.Meta.fields, "snapshot")
