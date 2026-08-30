from rest_framework import serializers

from apps.floor.models import DiningTable, FloorArea, RestaurantFloor
from apps.tenants.viewsets import get_request_tenant

FLOOR_COLS = 18
FLOOR_ROWS = 12
AREA_MIN_W = 4
AREA_MIN_H = 3


def _areas_overlap(x1, y1, w1, h1, x2, y2, w2, h2):
    return x1 < x2 + w2 and x1 + w1 > x2 and y1 < y2 + h2 and y1 + h1 > y2


def _pct_to_grid(left_pct, top_pct):
    return (
        min(FLOOR_COLS - 1, max(0, int(left_pct / 100 * FLOOR_COLS))),
        min(FLOOR_ROWS - 1, max(0, int(top_pct / 100 * FLOOR_ROWS))),
    )


def _validate_landmark_pct(attrs, instance, prefix):
    left = attrs.get(f"{prefix}_left_pct", getattr(instance, f"{prefix}_left_pct", None))
    top = attrs.get(f"{prefix}_top_pct", getattr(instance, f"{prefix}_top_pct", None))
    if left is None and top is None:
        return
    if left is None or top is None:
        raise serializers.ValidationError(f"{prefix.title()} position requires both coordinates.")
    if not (0 <= left <= 100 and 0 <= top <= 100):
        raise serializers.ValidationError(f"{prefix.title()} must stay within the floor.")
    gx, gy = _pct_to_grid(left, top)
    attrs[f"{prefix}_x"] = gx
    attrs[f"{prefix}_y"] = gy


class RestaurantFloorSerializer(serializers.ModelSerializer):
    area_count = serializers.SerializerMethodField()
    table_count = serializers.SerializerMethodField()

    class Meta:
        model = RestaurantFloor
        fields = (
            "id",
            "name",
            "sort_order",
            "entrance_x",
            "entrance_y",
            "entrance_left_pct",
            "entrance_top_pct",
            "billing_x",
            "billing_y",
            "billing_left_pct",
            "billing_top_pct",
            "area_count",
            "table_count",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "area_count", "table_count", "created_at", "updated_at")

    def get_area_count(self, obj):
        return obj.areas.count()

    def get_table_count(self, obj):
        return DiningTable.objects.filter(area__floor_id=obj.id).count()

    def validate(self, attrs):
        instance = self.instance
        for prefix in ("entrance", "billing"):
            _validate_landmark_pct(attrs, instance, prefix)
            x = attrs.get(f"{prefix}_x", getattr(instance, f"{prefix}_x", None))
            y = attrs.get(f"{prefix}_y", getattr(instance, f"{prefix}_y", None))
            if x is not None and y is not None:
                if x >= FLOOR_COLS or y >= FLOOR_ROWS:
                    raise serializers.ValidationError(f"{prefix.title()} must fit on the restaurant floor.")
        return attrs

    def create(self, validated_data):
        tenant = get_request_tenant(self.context["request"])
        validated_data["tenant"] = tenant
        return super().create(validated_data)


class FloorAreaSerializer(serializers.ModelSerializer):
    table_count = serializers.SerializerMethodField()
    floor_id = serializers.UUIDField(source="floor.id", read_only=True)

    class Meta:
        model = FloorArea
        fields = (
            "id",
            "floor",
            "floor_id",
            "name",
            "sort_order",
            "layout_x",
            "layout_y",
            "layout_w",
            "layout_h",
            "table_count",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "floor_id", "table_count", "created_at", "updated_at")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        tenant = get_request_tenant(request) if request else None
        if tenant is not None:
            self.fields["floor"] = serializers.PrimaryKeyRelatedField(
                queryset=RestaurantFloor.objects.filter(tenant=tenant),
            )

    def get_table_count(self, obj):
        return obj.tables.count()

    def validate(self, attrs):
        layout_x = attrs.get("layout_x", getattr(self.instance, "layout_x", 0))
        layout_y = attrs.get("layout_y", getattr(self.instance, "layout_y", 0))
        layout_w = attrs.get("layout_w", getattr(self.instance, "layout_w", 6))
        layout_h = attrs.get("layout_h", getattr(self.instance, "layout_h", 5))
        if layout_x + layout_w > FLOOR_COLS or layout_y + layout_h > FLOOR_ROWS:
            raise serializers.ValidationError("Area must fit on the restaurant floor.")
        if layout_w < AREA_MIN_W or layout_h < AREA_MIN_H:
            raise serializers.ValidationError(f"Area must be at least {AREA_MIN_W}×{AREA_MIN_H} cells so the label fits.")

        floor = attrs.get("floor") or (self.instance.floor if self.instance else None)
        if floor is not None:
            others = FloorArea.objects.filter(floor=floor)
            if self.instance:
                others = others.exclude(id=self.instance.id)
            for other in others:
                if _areas_overlap(
                    layout_x, layout_y, layout_w, layout_h,
                    other.layout_x, other.layout_y, other.layout_w, other.layout_h,
                ):
                    raise serializers.ValidationError("Area overlaps another zone on this floor.")
        return attrs

    def create(self, validated_data):
        tenant = get_request_tenant(self.context["request"])
        validated_data["tenant"] = tenant
        return super().create(validated_data)


def _area_contains(area, x, y):
    return area.layout_x <= x < area.layout_x + area.layout_w and area.layout_y <= y < area.layout_y + area.layout_h


class DiningTableSerializer(serializers.ModelSerializer):
    area_id = serializers.UUIDField(source="area.id", read_only=True, allow_null=True)
    area_name = serializers.CharField(source="area.name", read_only=True, allow_null=True)
    floor_id = serializers.SerializerMethodField()

    class Meta:
        model = DiningTable
        fields = (
            "id",
            "name",
            "seats",
            "zone",
            "area",
            "area_id",
            "area_name",
            "floor_id",
            "pos_x",
            "pos_y",
            "floor_x",
            "floor_y",
            "status",
            "sort_order",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "floor_id", "created_at", "updated_at")

    def get_floor_id(self, obj):
        if obj.area_id:
            return str(obj.area.floor_id)
        return None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        tenant = get_request_tenant(request) if request else None
        if tenant is not None:
            self.fields["area"] = serializers.PrimaryKeyRelatedField(
                queryset=FloorArea.objects.filter(tenant=tenant),
                allow_null=True,
                required=False,
            )

    def validate(self, attrs):
        area = attrs.get("area")
        if area is None and self.instance and self.instance.area_id:
            area = self.instance.area

        floor_x = attrs.get("floor_x", getattr(self.instance, "floor_x", 0))
        floor_y = attrs.get("floor_y", getattr(self.instance, "floor_y", 0))

        if floor_x >= FLOOR_COLS or floor_y >= FLOOR_ROWS:
            raise serializers.ValidationError("Table position must fit on the restaurant floor.")

        tenant = get_request_tenant(self.context["request"])
        table_id = getattr(self.instance, "id", None)
        clash = DiningTable.objects.filter(tenant=tenant, floor_x=floor_x, floor_y=floor_y)
        if area is not None:
            clash = clash.filter(area__floor_id=area.floor_id)
        if table_id:
            clash = clash.exclude(id=table_id)
        if clash.exists():
            raise serializers.ValidationError("Another table already occupies that spot.")

        if area is not None:
            floor = area.floor
            for prefix in ("entrance", "billing"):
                lx = getattr(floor, f"{prefix}_x", None)
                ly = getattr(floor, f"{prefix}_y", None)
                if lx == floor_x and ly == floor_y:
                    label = "entrance" if prefix == "entrance" else "billing counter"
                    raise serializers.ValidationError(f"That spot is reserved for the {label}.")

        if area is not None and not _area_contains(area, floor_x, floor_y):
            raise serializers.ValidationError("Table must be placed inside its dining area.")

        if area is not None:
            attrs["pos_x"] = floor_x - area.layout_x
            attrs["pos_y"] = floor_y - area.layout_y
            attrs["zone"] = area.name

        name = attrs.get("name", getattr(self.instance, "name", None))
        if name is not None:
            name = str(name).strip()
            attrs["name"] = name
            clash = DiningTable.objects.filter(tenant=tenant, name__iexact=name)
            if table_id:
                clash = clash.exclude(id=table_id)
            if clash.exists():
                raise serializers.ValidationError({"name": "A table with this name already exists."})

        return attrs

    def create(self, validated_data):
        tenant = get_request_tenant(self.context["request"])
        validated_data["tenant"] = tenant
        area = validated_data.get("area")
        if area and "floor_x" in validated_data:
            validated_data["pos_x"] = validated_data["floor_x"] - area.layout_x
            validated_data["pos_y"] = validated_data["floor_y"] - area.layout_y
            validated_data["zone"] = area.name
        return super().create(validated_data)

    def update(self, instance, validated_data):
        area = validated_data.get("area", instance.area)
        if area and "floor_x" in validated_data:
            validated_data["pos_x"] = validated_data["floor_x"] - area.layout_x
            validated_data["pos_y"] = validated_data["floor_y"] - area.layout_y
            validated_data["zone"] = area.name
        elif area:
            validated_data["zone"] = area.name
        return super().update(instance, validated_data)
