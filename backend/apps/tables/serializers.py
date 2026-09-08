from __future__ import annotations

from rest_framework import serializers

from apps.tables.models import Reservation, Table


class TableSerializer(serializers.ModelSerializer):
    display_name = serializers.CharField(read_only=True)

    class Meta:
        model = Table
        fields = (
            "id",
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
    name = serializers.CharField(required=False, allow_blank=True, default="")
    capacity = serializers.IntegerField(required=False, default=4, min_value=1)
    sort_order = serializers.IntegerField(required=False, default=0)


class TableUpdateSerializer(serializers.Serializer):
    code = serializers.SlugField(max_length=32, required=False)
    name = serializers.CharField(required=False, allow_blank=True)
    capacity = serializers.IntegerField(required=False, min_value=1)
    sort_order = serializers.IntegerField(required=False)
    is_active = serializers.BooleanField(required=False)


class TableStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Table.Status.choices)


class FloorTableSerializer(serializers.Serializer):
    table = TableSerializer()
    current_order_id = serializers.UUIDField(allow_null=True)
    current_order_number = serializers.CharField(allow_null=True)


class ReservationSerializer(serializers.ModelSerializer):
    table_code = serializers.CharField(
        source="table.code", read_only=True, allow_null=True
    )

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
            "created_at",
        )
        read_only_fields = ("id", "created_at")


class ReservationCreateSerializer(serializers.Serializer):
    guest_name = serializers.CharField(max_length=128)
    party_size = serializers.IntegerField(required=False, default=2, min_value=1)
    starts_at = serializers.DateTimeField(required=False)
    table_id = serializers.UUIDField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
