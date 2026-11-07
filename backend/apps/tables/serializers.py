from __future__ import annotations

from rest_framework import serializers

from apps.tables.models import Reservation, Table


class TableSerializer(serializers.ModelSerializer):
    display_name = serializers.CharField(read_only=True)

    class Meta:
        model = Table
        fields = (
            "id",
            "branch",
            "code",
            "name",
            "display_name",
            "capacity",
            "status",
            "sort_order",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")


class TableCreateSerializer(serializers.Serializer):
    code = serializers.SlugField(max_length=32)
    name = serializers.CharField(required=False, allow_blank=True, default="", max_length=128)
    capacity = serializers.IntegerField(required=False, default=4, min_value=1)
    sort_order = serializers.IntegerField(required=False, default=0)


class TableUpdateSerializer(serializers.Serializer):
    code = serializers.SlugField(max_length=32, required=False)
    name = serializers.CharField(required=False, allow_blank=True, max_length=128)
    capacity = serializers.IntegerField(required=False, min_value=1)
    sort_order = serializers.IntegerField(required=False)
    is_active = serializers.BooleanField(required=False)


class TableStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Table.Status.choices)


class FloorTableSerializer(serializers.Serializer):
    table = TableSerializer()
    current_order_id = serializers.UUIDField(allow_null=True)
    current_order_number = serializers.CharField(allow_null=True)
    joined_with = serializers.ListField(child=serializers.CharField())  # table-moves.md
    is_linked = serializers.BooleanField()


class ReservationSerializer(serializers.ModelSerializer):
    table_code = serializers.CharField(
        source="table.code", read_only=True, allow_null=True
    )
    hold_from = serializers.SerializerMethodField()
    hold_until = serializers.SerializerMethodField()
    capacity_warning = serializers.SerializerMethodField()

    class Meta:
        model = Reservation
        fields = (
            "id",
            "table",
            "table_code",
            "guest_name",
            "party_size",
            "starts_at",
            "notes",
            "status",
            "hold_from",
            "hold_until",
            "capacity_warning",
            "created_at",
        )
        read_only_fields = (
            "id",
            "hold_from",
            "hold_until",
            "capacity_warning",
            "created_at",
        )

    def get_hold_from(self, obj: Reservation):
        from apps.tables.services import reservation_hold_bounds

        hold_from, _ = reservation_hold_bounds(obj.starts_at)
        return hold_from

    def get_hold_until(self, obj: Reservation):
        from apps.tables.services import reservation_hold_bounds

        _, hold_until = reservation_hold_bounds(obj.starts_at)
        return hold_until

    def get_capacity_warning(self, obj: Reservation) -> bool:
        from apps.tables.services import capacity_warning

        return capacity_warning(table=obj.table, party_size=obj.party_size)


class ReservationCreateSerializer(serializers.Serializer):
    guest_name = serializers.CharField(max_length=128)
    party_size = serializers.IntegerField(required=False, default=2, min_value=1)
    starts_at = serializers.DateTimeField(required=False)
    table_id = serializers.UUIDField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class ReservationStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=[
            Reservation.Status.SEATED,
            Reservation.Status.CANCELLED,
            Reservation.Status.NO_SHOW,
        ]
    )
