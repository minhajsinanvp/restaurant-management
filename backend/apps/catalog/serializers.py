from rest_framework import serializers

from apps.catalog.models import Category, MenuItem
from apps.tenants.viewsets import get_request_tenant


class CategorySerializer(serializers.ModelSerializer):
    item_count = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ("id", "name", "sort_order", "is_active", "station", "item_count", "created_at", "updated_at")
        read_only_fields = ("id", "item_count", "created_at", "updated_at")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.printing.models import KitchenStation

        tenant = self.context.get("tenant") or get_request_tenant(self.context.get("request"))
        if tenant is not None:
            self.fields["station"] = serializers.PrimaryKeyRelatedField(
                queryset=KitchenStation.objects.filter(tenant=tenant),
                allow_null=True,
                required=False,
            )

    def get_item_count(self, obj):
        return obj.items.count()


class MenuItemSerializer(serializers.ModelSerializer):
    category_id = serializers.UUIDField(source="category.id", read_only=True)
    category_name = serializers.CharField(source="category.name", read_only=True)
    category_active = serializers.BooleanField(source="category.is_active", read_only=True)

    class Meta:
        model = MenuItem
        fields = (
            "id", "name", "description", "price",
            "price_half", "price_three_quarter", "price_quarter",
            "image_url", "is_veg", "available",
            "is_favourite", "is_active", "station", "category_id", "category_name", "category_active", "category",
            "created_at", "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.printing.models import KitchenStation

        tenant = self.context.get("tenant") or get_request_tenant(self.context.get("request"))
        if tenant is not None:
            self.fields["category"] = serializers.PrimaryKeyRelatedField(
                queryset=Category.objects.filter(tenant=tenant),
            )
            self.fields["station"] = serializers.PrimaryKeyRelatedField(
                queryset=KitchenStation.objects.filter(tenant=tenant),
                allow_null=True,
                required=False,
            )

    def validate_category(self, category):
        tenant = self.context.get("tenant") or get_request_tenant(self.context.get("request"))
        if tenant is None or category.tenant_id != tenant.id:
            raise serializers.ValidationError("Category not found.")
        return category

    def create(self, validated_data):
        tenant = self.context.get("tenant") or get_request_tenant(self.context["request"])
        validated_data["tenant"] = tenant
        return super().create(validated_data)
