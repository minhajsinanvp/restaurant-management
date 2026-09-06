from __future__ import annotations

from rest_framework import serializers

from apps.sync.models import SyncTransaction


class SyncTransactionInSerializer(serializers.Serializer):
    client_uuid = serializers.UUIDField()
    kind = serializers.CharField(max_length=64)
    payload = serializers.JSONField(required=False, default=dict)


class SyncBatchInSerializer(serializers.Serializer):
    transactions = SyncTransactionInSerializer(many=True)


class SyncTransactionOutSerializer(serializers.ModelSerializer):
    class Meta:
        model = SyncTransaction
        fields = ("id", "client_uuid", "kind", "status", "created_at")
