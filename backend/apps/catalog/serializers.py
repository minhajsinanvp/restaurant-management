from __future__ import annotations

from rest_framework import serializers

from apps.catalog.models import Category, MenuItem, MenuItemVariant


class CategorySerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = (
            "id",
            "name",
            "slug",
            "sort_order",
            "is_active",
            "image_url",
            "print_station",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "slug", "image_url", "created_at", "updated_at")

    def get_image_url(self, obj: Category) -> str | None:
        if not obj.image:
            return None
        request = self.context.get("request")
        url = obj.image.url
        if request is not None:
            return request.build_absolute_uri(url)
        return url


class CategoryCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=128)
    sort_order = serializers.IntegerField(required=False, default=0)
    # KOT station code ("" = branch default kitchen) — print-jobs.md § Routing
    print_station = serializers.SlugField(
        max_length=32, required=False, allow_blank=True, default=""
    )


class CategoryUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=128, required=False)
    sort_order = serializers.IntegerField(required=False)
    is_active = serializers.BooleanField(required=False)
    print_station = serializers.SlugField(max_length=32, required=False, allow_blank=True)


class CategoryImageUploadSerializer(serializers.Serializer):
    image = serializers.ImageField()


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
    tax_profile_id = serializers.PrimaryKeyRelatedField(
        source="tax_profile", read_only=True, allow_null=True
    )
    tax_rate = serializers.SerializerMethodField()
    image_url = serializers.SerializerMethodField()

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
            "tax_profile_id",
            "tax_rate",
            "is_active",
            "sort_order",
            "image_url",
            "print_station",
            "variants",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "slug", "image_url", "created_at", "updated_at")

    def get_tax_rate(self, obj: MenuItem) -> str:
        from apps.core.tax_services import resolve_tax_rate

        return str(resolve_tax_rate(tenant=obj.tenant, menu_item=obj))

    def get_image_url(self, obj: MenuItem) -> str | None:
        if not obj.image:
            return None
        request = self.context.get("request")
        url = obj.image.url
        if request is not None:
            return request.build_absolute_uri(url)
        return url


class MenuItemCreateSerializer(serializers.Serializer):
    category_id = serializers.UUIDField()
    name = serializers.CharField(max_length=255)
    base_price = serializers.DecimalField(max_digits=12, decimal_places=2)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    currency_code = serializers.CharField(required=False, max_length=3)
    is_veg = serializers.BooleanField(required=False, allow_null=True, default=None)
    tax_profile_id = serializers.UUIDField(required=False, allow_null=True)
    sort_order = serializers.IntegerField(required=False, default=0)


class MenuItemUpdateSerializer(serializers.Serializer):
    category_id = serializers.UUIDField(required=False)
    name = serializers.CharField(max_length=255, required=False)
    base_price = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False
    )
    description = serializers.CharField(required=False, allow_blank=True)
    is_veg = serializers.BooleanField(required=False, allow_null=True)
    tax_profile_id = serializers.UUIDField(required=False, allow_null=True)
    sort_order = serializers.IntegerField(required=False)
    is_active = serializers.BooleanField(required=False)
    print_station = serializers.SlugField(max_length=32, required=False, allow_blank=True)


class MenuItemImageUploadSerializer(serializers.Serializer):
    image = serializers.ImageField()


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
