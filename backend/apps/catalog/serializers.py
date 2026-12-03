from __future__ import annotations

from decimal import Decimal

from rest_framework import serializers

from apps.catalog.models import (
    COOK_MINUTES_MAX,
    COOK_MINUTES_MIN,
    KITCHEN_NOTE_TEXT_MAX,
    MODIFIER_MAX_GROUPS_PER_ITEM,
    MODIFIER_MAX_OPTIONS_PER_GROUP,
    MODIFIER_MAX_SELECT,
    MODIFIER_NAME_MAX,
    RECIPE_SHARE_MAX,
    RECIPE_SHARE_MIN,
    SHORT_CODE_MAX,
    SHORT_CODE_RE,
    VARIANT_SHORT_NAME_ERROR,
    VARIANT_SHORT_NAME_MAX,
    Category,
    KitchenNote,
    MenuItem,
    MenuItemPromotion,
    MenuItemVariant,
    ModifierGroup,
    ModifierOption,
)
from apps.core.serializers import StaffRefSerializer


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
        # print_station: read-only since 2026-10-18 — superadmin sets it via KOT sections
        # (print-jobs.md § Printer map).
        read_only_fields = ("id", "slug", "image_url", "print_station", "created_at", "updated_at")

    def get_image_url(self, obj: Category) -> str | None:
        if not obj.image:
            return None
        request = self.context.get("request")
        url = obj.image.url
        if request is not None:
            return request.build_absolute_uri(url)
        return url


# ``print_station`` is not an input here (ignored if sent): KOT routing is superadmin-only
# since 2026-10-18 (catalog.md, print-jobs.md § Printer map).
class CategoryCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=128)
    sort_order = serializers.IntegerField(required=False, default=0)


class CategoryUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=128, required=False)
    sort_order = serializers.IntegerField(required=False)
    is_active = serializers.BooleanField(required=False)


class CategoryImageUploadSerializer(serializers.Serializer):
    image = serializers.ImageField()


class MenuItemVariantSerializer(serializers.ModelSerializer):
    class Meta:
        model = MenuItemVariant
        fields = (
            "id",
            "name",
            "short_name",  # bills only: "Biriyani (H)" (receipt.md § Bill looks › Size short names)
            "price",
            "currency_code",
            "is_active",
            "sort_order",
            "recipe_share",  # part of the item's recipe one unit uses (reporting.md § Item profit)
        )
        read_only_fields = ("id",)


class PromotionSerializer(serializers.ModelSerializer):
    """``Promotion`` (promote-item.md § Read): the run on now."""

    started_by = StaffRefSerializer(read_only=True, allow_null=True)

    class Meta:
        model = MenuItemPromotion
        fields = ("id", "started_at", "ends_at", "started_by")
        read_only_fields = fields


class MenuItemSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    variants = MenuItemVariantSerializer(many=True, read_only=True)
    tax_profile_id = serializers.PrimaryKeyRelatedField(
        source="tax_profile", read_only=True, allow_null=True
    )
    tax_rate = serializers.SerializerMethodField()
    image_url = serializers.SerializerMethodField()
    modifier_groups = serializers.SerializerMethodField()
    modifier_group_ids = serializers.SerializerMethodField()
    # Service speed (service-speed.md § 2): read-only, from ``orders.kitchen_times``. The
    # list view passes ``normal_times`` for every item in the context (one query).
    normal_minutes = serializers.SerializerMethodField()
    normal_source = serializers.SerializerMethodField()
    learned_lines = serializers.SerializerMethodField()
    # promote-item.md: the promotion on now (``selectors`` prefetch ``open_promotions``) or null.
    promotion = serializers.SerializerMethodField()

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
            "is_available",  # false = not available right now (item-availability.md)
            "sort_order",
            "image_url",
            "print_station",  # read-only (KOT item override; print-jobs.md § Printer map)
            "packing_charge",  # packing-charge.md (per unit, parcel bills)
            "short_code",  # quick-bill search code (quick-bill.md § Short codes)
            "cooking_time",  # service-speed.md § 2 — false = drinks / ready snacks
            "cook_minutes",  # the shop's own normal minutes (1–180) or null
            "normal_minutes",
            "normal_source",
            "learned_lines",
            "promotion",
            "variants",
            "modifier_groups",
            "modifier_group_ids",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "slug", "image_url", "print_station", "created_at", "updated_at")

    @staticmethod
    def _modifier_links(obj: MenuItem):
        """All links in display order — ``selectors._item_modifier_links_prefetch`` attr, or a
        query when the item was loaded without it."""
        links = getattr(obj, "all_modifier_links", None)
        if links is None:
            links = list(
                obj.modifier_group_links.select_related("group").order_by(
                    "sort_order", "created_at"
                )
            )
            obj.all_modifier_links = links
        return links

    def get_modifier_group_ids(self, obj: MenuItem) -> list[str]:
        """Every linked group id in link order, incl. inactive / empty groups — the admin
        item editor PUTs the full list back (modifiers.md)."""
        return [str(link.group_id) for link in self._modifier_links(obj)]

    def get_modifier_groups(self, obj: MenuItem) -> list[dict]:
        """Active groups with ≥1 active option, in link order (modifiers.md, POS shape)."""
        out = []
        for link in self._modifier_links(obj):
            group = link.group
            if not group.is_active:
                continue
            options = getattr(group, "active_options", None)
            if options is None:
                options = group.options.filter(is_active=True).order_by("sort_order", "name")
            opts = [{"id": str(o.id), "name": o.name, "price": f"{o.price:.2f}"} for o in options]
            if not opts:
                continue
            out.append(
                {
                    "id": str(group.id),
                    "name": group.name,
                    "min_select": group.min_select,
                    "max_select": group.max_select,
                    "options": opts,
                }
            )
        return out

    def _normal(self, obj: MenuItem):
        normals = self.context.get("normal_times")
        if normals is None or obj.id not in normals:
            # Not passed (one item: detail / create / update): one query, kept for reuse.
            from apps.orders.kitchen_times import normal_times_for_items

            if normals is None:
                normals = {}
                if isinstance(self.context, dict):
                    self.context["normal_times"] = normals
            normals.update(normal_times_for_items(obj.tenant, [obj]))
        return normals[obj.id]

    def get_normal_minutes(self, obj: MenuItem) -> float | None:
        return self._normal(obj).minutes

    def get_normal_source(self, obj: MenuItem) -> str | None:
        return self._normal(obj).source

    def get_learned_lines(self, obj: MenuItem) -> int:
        return self._normal(obj).learned_lines

    def get_promotion(self, obj: MenuItem) -> dict | None:
        from apps.catalog.promotion_services import current_promotion

        promotion = current_promotion(obj)
        return PromotionSerializer(promotion).data if promotion is not None else None

    def get_tax_rate(self, obj: MenuItem) -> str:
        from apps.core.tax_services import resolve_tax_rate, shop_tax_rate

        # A list passes ``tenant`` (no per-dish shop load) and the shop's own rate is looked
        # up once per call, only when a dish has no active profile (call audit 2026-12-03).
        tenant = self.context.get("tenant") if isinstance(self.context, dict) else None
        if tenant is None:
            return str(resolve_tax_rate(tenant=obj.tenant, menu_item=obj))
        shop_rate = None
        profile = getattr(obj, "tax_profile", None)
        if profile is None or not profile.is_active:
            shop_rate = self.context.get("_shop_tax_rate")
            if shop_rate is None:
                shop_rate = self.context["_shop_tax_rate"] = shop_tax_rate(tenant)
        return str(resolve_tax_rate(tenant=tenant, menu_item=obj, shop_rate=shop_rate))

    def get_image_url(self, obj: MenuItem) -> str | None:
        if not obj.image:
            return None
        request = self.context.get("request")
        url = obj.image.url
        if request is not None:
            return request.build_absolute_uri(url)
        return url


def _packing_charge_field(**kwargs):
    """Per-unit packing charge (packing-charge.md): money, 2 dp, ≥ 0."""
    return serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0"),
        required=False,
        error_messages={"min_value": "Packing charge can't be negative."},
        **kwargs,
    )


# --- short code (quick-bill.md § Short codes and top sellers) ---------------------------

SHORT_CODE_TAKEN = "Another item already uses this code"
SHORT_CODE_INVALID = "Use letters and digits only."


def _short_code_field():
    return serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,  # null = clear, same as ""
        max_length=SHORT_CODE_MAX,
        error_messages={"max_length": f"Use at most {SHORT_CODE_MAX} letters or digits."},
    )


class _ShortCodeMixin:
    """``short_code``: trimmed, upper-cased, A–Z / 0–9 only, unique in the shop when set.

    Context: ``tenant`` (required for the uniqueness check) and ``item`` (update: itself
    never clashes). The DB constraint backs this up under a race (view maps it to the same
    400)."""

    def validate_short_code(self, value):
        code = (value or "").strip().upper()
        if not SHORT_CODE_RE.fullmatch(code):
            raise serializers.ValidationError(SHORT_CODE_INVALID)
        tenant = self.context.get("tenant")
        if code and tenant is not None:
            clash = MenuItem.objects.for_tenant(tenant).filter(short_code=code)
            item = self.context.get("item")
            if item is not None:
                clash = clash.exclude(pk=item.pk)
            if clash.exists():
                raise serializers.ValidationError(SHORT_CODE_TAKEN)
        return code


# --- cooking time (service-speed.md § 2) ----------------------------------------------

COOK_MINUTES_RANGE = f"Minutes must be a whole number from {COOK_MINUTES_MIN} to {COOK_MINUTES_MAX}."


def _cook_minutes_field():
    """The shop's own normal minutes: whole 1–180; null = clear (learn from sales)."""
    return serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=COOK_MINUTES_MIN,
        max_value=COOK_MINUTES_MAX,
        error_messages={
            "invalid": COOK_MINUTES_RANGE,
            "min_value": COOK_MINUTES_RANGE,
            "max_value": COOK_MINUTES_RANGE,
            "max_string_length": COOK_MINUTES_RANGE,
        },
    )


# --- sizes on the item form (catalog.md § Sizes on the item form) ----------------------

ITEM_SIZES_MAX = 20
ITEM_PRICE_MISSING = "Enter a price, or add sizes."


def _size_price_field():
    return serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0"))


class NewItemSizeSerializer(serializers.Serializer):
    """A size added with the item: ``{name, price}``."""

    name = serializers.CharField(max_length=64)
    price = _size_price_field()


class ItemSizeSerializer(serializers.Serializer):
    """One row of the item's whole size list on PATCH: ``{id, price}`` keeps a size,
    ``{name, price}`` adds one."""

    id = serializers.UUIDField(required=False)
    name = serializers.CharField(max_length=64, required=False)
    price = _size_price_field()

    def validate(self, attrs):
        if "id" not in attrs and not attrs.get("name"):
            raise serializers.ValidationError({"name": ["This field is required."]})
        return attrs


class MenuItemCreateSerializer(_ShortCodeMixin, serializers.Serializer):
    category_id = serializers.UUIDField()
    name = serializers.CharField(max_length=255)
    # Optional with sizes: omitted → the lowest size price (create_menu_item).
    base_price = serializers.DecimalField(max_digits=12, decimal_places=2, required=False)
    variants = serializers.ListField(
        child=NewItemSizeSerializer(), required=False, min_length=1, max_length=ITEM_SIZES_MAX
    )
    description = serializers.CharField(required=False, allow_blank=True, default="")
    currency_code = serializers.CharField(required=False, max_length=3)
    is_veg = serializers.BooleanField(required=False, allow_null=True, default=None)
    tax_profile_id = serializers.UUIDField(required=False, allow_null=True)
    sort_order = serializers.IntegerField(required=False, default=0)
    packing_charge = _packing_charge_field(default=Decimal("0"))
    short_code = _short_code_field()
    cooking_time = serializers.BooleanField(required=False, default=True)
    cook_minutes = _cook_minutes_field()

    def validate(self, attrs):
        if "base_price" not in attrs and not attrs.get("variants"):
            raise serializers.ValidationError({"base_price": [ITEM_PRICE_MISSING]})
        return attrs


class MenuItemUpdateSerializer(_ShortCodeMixin, serializers.Serializer):
    category_id = serializers.UUIDField(required=False)
    name = serializers.CharField(max_length=255, required=False)
    base_price = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False
    )
    # The item's whole size list after the save (set_item_sizes); [] = no sizes.
    variants = serializers.ListField(
        child=ItemSizeSerializer(), required=False, max_length=ITEM_SIZES_MAX
    )
    description = serializers.CharField(required=False, allow_blank=True)
    is_veg = serializers.BooleanField(required=False, allow_null=True)
    tax_profile_id = serializers.UUIDField(required=False, allow_null=True)
    sort_order = serializers.IntegerField(required=False)
    is_active = serializers.BooleanField(required=False)
    is_available = serializers.BooleanField(required=False)
    packing_charge = _packing_charge_field()
    short_code = _short_code_field()
    cooking_time = serializers.BooleanField(required=False)
    cook_minutes = _cook_minutes_field()


ITEM_AVAILABILITY_MAX_IDS = 500


class ItemAvailabilitySerializer(serializers.Serializer):
    """Bulk available / not available — item-availability.md § Bulk. Exactly one scope."""

    is_available = serializers.BooleanField()
    item_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        min_length=1,
        max_length=ITEM_AVAILABILITY_MAX_IDS,
    )
    category_id = serializers.UUIDField(required=False)
    all = serializers.BooleanField(required=False)

    def validate(self, attrs):
        scopes = [k for k in ("item_ids", "category_id") if k in attrs]
        if attrs.get("all"):
            scopes.append("all")
        if len(scopes) != 1:
            raise serializers.ValidationError(
                "Send exactly one of item_ids, category_id or all."
            )
        return attrs


class MenuItemImageUploadSerializer(serializers.Serializer):
    image = serializers.ImageField()


RECIPE_SHARE_RANGE = f"Recipe share must be from {RECIPE_SHARE_MIN} to {RECIPE_SHARE_MAX}."


def _recipe_share_field():
    """Size share of the item's recipe (reporting.md § Item profit): 0.001–99.999, 3 dp."""
    return serializers.DecimalField(
        max_digits=6,
        decimal_places=3,
        min_value=RECIPE_SHARE_MIN,
        max_value=RECIPE_SHARE_MAX,
        required=False,
        error_messages={
            "min_value": RECIPE_SHARE_RANGE,
            "max_value": RECIPE_SHARE_RANGE,
            "max_whole_digits": RECIPE_SHARE_RANGE,
        },
    )


def _variant_short_name_field():
    """catalog.md § API: ends trimmed (DRF trims before the length check), 0–6 characters,
    case kept; "" clears it."""
    return serializers.CharField(
        max_length=VARIANT_SHORT_NAME_MAX,
        required=False,
        allow_blank=True,
        error_messages={"max_length": VARIANT_SHORT_NAME_ERROR},
    )


class VariantCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=64)
    price = serializers.DecimalField(max_digits=12, decimal_places=2)
    sort_order = serializers.IntegerField(required=False, default=0)
    currency_code = serializers.CharField(required=False, max_length=3)
    recipe_share = _recipe_share_field()  # omitted → 1 (re-add keeps the old share)
    short_name = _variant_short_name_field()  # omitted → "" (re-add keeps the old one)


class VariantUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=64, required=False)
    price = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False
    )
    sort_order = serializers.IntegerField(required=False)
    is_active = serializers.BooleanField(required=False)
    recipe_share = _recipe_share_field()
    short_name = _variant_short_name_field()


# --- modifiers (modifiers.md) ----------------------------------------------------------


class ModifierOptionSerializer(serializers.ModelSerializer):
    tenant_id = serializers.UUIDField(read_only=True)
    group_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = ModifierOption
        fields = ("id", "tenant_id", "group_id", "name", "price", "is_active", "sort_order")
        read_only_fields = fields


class ModifierGroupSerializer(serializers.ModelSerializer):
    tenant_id = serializers.UUIDField(read_only=True)
    options = serializers.SerializerMethodField()

    class Meta:
        model = ModifierGroup
        fields = (
            "id",
            "tenant_id",
            "name",
            "min_select",
            "max_select",
            "is_active",
            "sort_order",
            "options",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_options(self, obj: ModifierGroup) -> list[dict]:
        options = getattr(obj, "listed_options", None)
        if options is None:
            options = obj.options.filter(is_active=True).order_by("sort_order", "name")
        return ModifierOptionSerializer(options, many=True).data


class ModifierOptionInputSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=MODIFIER_NAME_MAX)
    price = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0"), required=False, default=Decimal("0")
    )
    # Omitted → after the existing options (inline: payload order).
    sort_order = serializers.IntegerField(required=False, min_value=0)


class ModifierGroupCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=MODIFIER_NAME_MAX)
    min_select = serializers.IntegerField(
        required=False, default=0, min_value=0, max_value=MODIFIER_MAX_SELECT
    )
    max_select = serializers.IntegerField(
        required=False, default=1, min_value=1, max_value=MODIFIER_MAX_SELECT
    )
    sort_order = serializers.IntegerField(required=False, default=0, min_value=0)
    options = ModifierOptionInputSerializer(
        many=True, required=False, max_length=MODIFIER_MAX_OPTIONS_PER_GROUP
    )


class ModifierGroupUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=MODIFIER_NAME_MAX, required=False)
    min_select = serializers.IntegerField(
        required=False, min_value=0, max_value=MODIFIER_MAX_SELECT
    )
    max_select = serializers.IntegerField(
        required=False, min_value=1, max_value=MODIFIER_MAX_SELECT
    )
    sort_order = serializers.IntegerField(required=False, min_value=0)
    is_active = serializers.BooleanField(required=False)


class ModifierOptionUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=MODIFIER_NAME_MAX, required=False)
    price = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0"), required=False
    )
    sort_order = serializers.IntegerField(required=False, min_value=0)
    is_active = serializers.BooleanField(required=False)


class ItemModifierGroupsSerializer(serializers.Serializer):
    group_ids = serializers.ListField(
        child=serializers.UUIDField(), allow_empty=True, max_length=MODIFIER_MAX_GROUPS_PER_ITEM
    )


# --- preset kitchen notes (kitchen-notes.md) -------------------------------------------

# Input bounds only; the service normalises whitespace, then enforces 30 chars / 40 presets.
_NOTE_TEXT_INPUT_MAX = KITCHEN_NOTE_TEXT_MAX * 4
_NOTE_MAX_CATEGORY_IDS = 200
_SORT_ORDER_MAX = 1_000_000


class KitchenNoteSerializer(serializers.ModelSerializer):
    tenant_id = serializers.UUIDField(read_only=True)
    category_ids = serializers.SerializerMethodField()

    class Meta:
        model = KitchenNote
        fields = (
            "id",
            "tenant_id",
            "text",
            "category_ids",
            "sort_order",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_category_ids(self, obj: KitchenNote) -> list[str]:
        """Linked categories in category display order; [] = offered on every item."""
        links = getattr(obj, "listed_category_links", None)
        if links is None:
            from apps.catalog.kitchen_note_services import note_category_ids

            return note_category_ids(obj)
        return [str(link.category_id) for link in links]


class KitchenNoteCreateSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=_NOTE_TEXT_INPUT_MAX)
    category_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        default=list,
        allow_empty=True,
        max_length=_NOTE_MAX_CATEGORY_IDS,
    )
    # Omitted → after the shop's active presets.
    sort_order = serializers.IntegerField(
        required=False, min_value=0, max_value=_SORT_ORDER_MAX
    )


class KitchenNoteUpdateSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=_NOTE_TEXT_INPUT_MAX, required=False)
    category_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        allow_empty=True,
        max_length=_NOTE_MAX_CATEGORY_IDS,
    )
    sort_order = serializers.IntegerField(
        required=False, min_value=0, max_value=_SORT_ORDER_MAX
    )
    is_active = serializers.BooleanField(required=False)
