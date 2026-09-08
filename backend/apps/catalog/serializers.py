from __future__ import annotations

from rest_framework import serializers

from apps.catalog.models import Category, MenuItem, MenuItemVariant


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = (
            "id",
            "name",
            "slug",
            "sort_order",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "slug", "created_at", "updated_at")


class CategoryCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=128)
    sort_order = serializers.IntegerField(required=False, default=0)


class CategoryUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=128, required=False)
    sort_order = serializers.IntegerField(required=False)
    is_active = serializers.BooleanField(required=False)


class MenuItemVariantSerializer(serializers.ModelSerializer):
    class Meta:
        model = MenuItemVariant
        fields = (
            "id",
            "name",
            "price",
            "currency_code",
            "is_active",
            "sort_order",
        )
        read_only_fields = ("id",)


class MenuItemSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    variants = MenuItemVariantSerializer(many=True, read_only=True)

    class Meta:
        model = MenuItem
        fields = (
            "id",
            "category",
            "category_name",
            "name",
            "slug",
            "description",
            "base_price",
            "currency_code",
            "is_veg",
            "is_active",
            "sort_order",
            "variants",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "slug", "created_at", "updated_at")


class MenuItemCreateSerializer(serializers.Serializer):
    category_id = serializers.UUIDField()
    name = serializers.CharField(max_length=255)
    base_price = serializers.DecimalField(max_digits=12, decimal_places=2)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    currency_code = serializers.CharField(required=False, max_length=3)
    is_veg = serializers.BooleanField(required=False, allow_null=True, default=None)
    sort_order = serializers.IntegerField(required=False, default=0)


class MenuItemUpdateSerializer(serializers.Serializer):
    category_id = serializers.UUIDField(required=False)
    name = serializers.CharField(max_length=255, required=False)
    base_price = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False
    )
    description = serializers.CharField(required=False, allow_blank=True)
    is_veg = serializers.BooleanField(required=False, allow_null=True)
    sort_order = serializers.IntegerField(required=False)
    is_active = serializers.BooleanField(required=False)


class VariantCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=64)
    price = serializers.DecimalField(max_digits=12, decimal_places=2)
    sort_order = serializers.IntegerField(required=False, default=0)
    currency_code = serializers.CharField(required=False, max_length=3)


class VariantUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=64, required=False)
    price = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False
    )
    sort_order = serializers.IntegerField(required=False)
    is_active = serializers.BooleanField(required=False)
