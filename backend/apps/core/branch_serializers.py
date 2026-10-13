from __future__ import annotations

from rest_framework import serializers

from apps.core.models import Branch


class BranchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Branch
        fields = (
            "id",
            "code",
            "name",
            "address",
            "gstin",
            "fssai_license",
            "state_code",
            "phone",
            "is_default",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "is_default", "created_at", "updated_at")


class BranchCreateSerializer(serializers.Serializer):
    code = serializers.SlugField(max_length=64)
    name = serializers.CharField(required=False, allow_blank=True, default="")
    address = serializers.CharField(required=False, allow_blank=True, default="")
    make_default = serializers.BooleanField(required=False, default=False)
    gstin = serializers.CharField(required=False, allow_blank=True, max_length=20)
    fssai_license = serializers.CharField(required=False, allow_blank=True, max_length=20)
    state_code = serializers.CharField(required=False, allow_blank=True, max_length=2)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=32)


class BranchUpdateSerializer(serializers.Serializer):
    code = serializers.SlugField(max_length=64, required=False)
    name = serializers.CharField(required=False, allow_blank=True)
    address = serializers.CharField(required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)
    gstin = serializers.CharField(required=False, allow_blank=True, max_length=20)
    fssai_license = serializers.CharField(required=False, allow_blank=True, max_length=20)
    state_code = serializers.CharField(required=False, allow_blank=True, max_length=2)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=32)
