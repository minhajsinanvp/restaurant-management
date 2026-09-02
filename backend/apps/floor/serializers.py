from rest_framework import serializers

from apps.floor.models import DiningTable, FloorArea, RestaurantFloor, TableGroup, TableGroupKind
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


class TableGroupTableSummarySerializer(serializers.ModelSerializer):
    area_name = serializers.CharField(source="area.name", read_only=True, allow_null=True)

    class Meta:
        model = DiningTable
        fields = ("id", "name", "seats", "status", "area_name", "is_shareable")


class TableGroupSerializer(serializers.ModelSerializer):
    tables = TableGroupTableSummarySerializer(many=True, read_only=True)
    table_ids = serializers.ListField(
        child=serializers.UUIDField(),
        write_only=True,
        required=False,
    )
    primary_table_id = serializers.UUIDField(source="primary_table_id", read_only=True, allow_null=True)
    total_seats = serializers.SerializerMethodField()

    class Meta:
        model = TableGroup
        fields = (
            "id",
            "name",
            "kind",
            "primary_table_id",
            "tables",
            "table_ids",
            "total_seats",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "primary_table_id", "tables", "total_seats", "created_at", "updated_at")

    def get_total_seats(self, obj):
        return sum(t.seats for t in obj.tables.all())

    def validate(self, attrs):
        table_ids = attrs.get("table_ids")
        kind = attrs.get("kind", getattr(self.instance, "kind", TableGroupKind.FAMILY))
        if table_ids is not None:
            tenant = get_request_tenant(self.context["request"])
            tables = list(DiningTable.objects.filter(tenant=tenant, id__in=table_ids))
            if len(tables) != len(set(table_ids)):
                raise serializers.ValidationError({"table_ids": "One or more tables were not found."})
            if kind == TableGroupKind.SHARED and len(tables) != 1:
                raise serializers.ValidationError({"table_ids": "Shared seating groups must contain exactly one table."})
            if kind in (TableGroupKind.FAMILY, TableGroupKind.COMBINED) and len(tables) < 2:
                raise serializers.ValidationError(
                    {"table_ids": "Family and combined groups need at least two tables."}
                )
            other_groups = DiningTable.objects.filter(tenant=tenant, id__in=table_ids).exclude(
                group_id=self.instance.id if self.instance else None,
            ).exclude(group__isnull=True)
            if other_groups.exists():
                names = ", ".join(t.name for t in other_groups[:5])
                raise serializers.ValidationError({"table_ids": f"Already in another group: {names}"})
        name = attrs.get("name", getattr(self.instance, "name", None))
        if name is not None:
            name = str(name).strip()
            attrs["name"] = name
            tenant = get_request_tenant(self.context["request"])
            clash = TableGroup.objects.filter(tenant=tenant, name__iexact=name)
            if self.instance:
                clash = clash.exclude(id=self.instance.id)
            if clash.exists():
                raise serializers.ValidationError({"name": "A group with this name already exists."})
        return attrs

    def _apply_tables(self, group, table_ids):
        tenant = get_request_tenant(self.context["request"])
        DiningTable.objects.filter(tenant=tenant, group=group).update(group=None, is_shareable=False)
        if not table_ids:
            group.primary_table = None
            group.save(update_fields=["primary_table", "updated_at"])
            return
        tables = list(DiningTable.objects.filter(tenant=tenant, id__in=table_ids).order_by("sort_order", "name"))
        for table in tables:
            table.group = group
            table.is_shareable = group.kind == TableGroupKind.SHARED
            table.save(update_fields=["group", "is_shareable", "updated_at"])
        if not group.primary_table_id or group.primary_table_id not in table_ids:
            group.primary_table = tables[0]
            group.save(update_fields=["primary_table", "updated_at"])

    def create(self, validated_data):
        table_ids = validated_data.pop("table_ids", [])
        tenant = get_request_tenant(self.context["request"])
        validated_data["tenant"] = tenant
        group = super().create(validated_data)
        if table_ids:
            self._apply_tables(group, table_ids)
        return group

    def update(self, instance, validated_data):
        table_ids = validated_data.pop("table_ids", None)
        group = super().update(instance, validated_data)
        if table_ids is not None:
            self._apply_tables(group, table_ids)
        elif "kind" in validated_data:
            is_shared = group.kind == TableGroupKind.SHARED
            group.tables.update(is_shareable=is_shared)
        return group


class DiningTableSerializer(serializers.ModelSerializer):
    area_id = serializers.UUIDField(source="area.id", read_only=True, allow_null=True)
    area_name = serializers.CharField(source="area.name", read_only=True, allow_null=True)
    floor_id = serializers.SerializerMethodField()
    group_id = serializers.UUIDField(source="group.id", read_only=True, allow_null=True)
    group_name = serializers.CharField(source="group.name", read_only=True, allow_null=True)
    group_kind = serializers.CharField(source="group.kind", read_only=True, allow_null=True)
    group_primary_table_id = serializers.SerializerMethodField()
    group_table_ids = serializers.SerializerMethodField()
    group_table_names = serializers.SerializerMethodField()

    class Meta:
        model = DiningTable
        fields = (
            "id",
            "name",
            "seats",
            "is_shareable",
            "zone",
            "area",
            "area_id",
            "area_name",
            "floor_id",
            "group",
            "group_id",
            "group_name",
            "group_kind",
            "group_primary_table_id",
            "group_table_ids",
            "group_table_names",
            "pos_x",
            "pos_y",
            "floor_x",
            "floor_y",
            "status",
            "sort_order",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "floor_id",
            "group_id",
            "group_name",
            "group_kind",
            "group_primary_table_id",
            "group_table_ids",
            "group_table_names",
            "created_at",
            "updated_at",
        )

    def get_group_primary_table_id(self, obj):
        if not obj.group_id or not obj.group.primary_table_id:
            return None
        return str(obj.group.primary_table_id)

    def get_group_table_ids(self, obj):
        if not obj.group_id:
            return []
        return [str(t.id) for t in obj.group.tables.order_by("sort_order", "name")]

    def get_group_table_names(self, obj):
        if not obj.group_id:
            return []
        return [t.name for t in obj.group.tables.order_by("sort_order", "name")]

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
            self.fields["group"] = serializers.PrimaryKeyRelatedField(
                queryset=TableGroup.objects.filter(tenant=tenant),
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

        is_shareable = attrs.get("is_shareable", getattr(self.instance, "is_shareable", False))
        group = attrs.get("group", getattr(self.instance, "group", None))
        if is_shareable and group is not None and group.kind != TableGroupKind.SHARED:
            raise serializers.ValidationError(
                {"is_shareable": "Shareable flag applies to standalone tables or shared groups only."}
            )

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
