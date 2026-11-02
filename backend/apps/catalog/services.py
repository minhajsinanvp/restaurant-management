from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone
from django.utils.text import slugify

from apps.catalog.models import (
    COOK_MINUTES_MAX,
    COOK_MINUTES_MIN,
    RECIPE_SHARE_MAX,
    RECIPE_SHARE_MIN,
    SHORT_CODE_MAX,
    SHORT_CODE_RE,
    VARIANT_SHORT_NAME_ERROR,
    VARIANT_SHORT_NAME_MAX,
    Category,
    MenuItem,
    MenuItemPromotion,
    MenuItemVariant,
)
from apps.catalog.promotion_services import stop_promotion
from apps.core.models import Tenant


def clean_short_code(value) -> str:
    """Quick-bill search code (quick-bill.md § Short codes): trimmed, upper case, A–Z / 0–9,
    at most 8; None / "" = none. Raises ``ValueError`` otherwise. Uniqueness is the
    serializer's job (friendly 400) backed by the DB constraint."""
    code = (value or "").strip().upper()
    if len(code) > SHORT_CODE_MAX or not SHORT_CODE_RE.fullmatch(code):
        raise ValueError(f"Short code: use at most {SHORT_CODE_MAX} letters or digits")
    return code


def clean_cook_minutes(value) -> int | None:
    """The shop's own normal minutes (service-speed.md § 2): whole 1–180; None = learn."""
    if value is None:
        return None
    minutes = int(value)
    if minutes != value or not COOK_MINUTES_MIN <= minutes <= COOK_MINUTES_MAX:
        raise ValueError(
            f"Minutes must be a whole number from {COOK_MINUTES_MIN} to {COOK_MINUTES_MAX}"
        )
    return minutes


def clean_recipe_share(value) -> Decimal:
    """Size share of the item's recipe (reporting.md § Item profit): 3 dp, 0.001–99.999."""
    share = Decimal(value).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    if share < RECIPE_SHARE_MIN or share > RECIPE_SHARE_MAX:
        raise ValueError(f"Recipe share must be from {RECIPE_SHARE_MIN} to {RECIPE_SHARE_MAX}")
    return share


def clean_variant_short_name(value) -> str:
    """Size short name for bills (receipt.md § Bill looks › Size short names): spaces at the
    ends removed, case kept as typed, at most 6 characters; None / "" = none (the bill then
    uses the first letter of the size name). Raises ``ValueError`` when longer."""
    short = (value or "").strip()
    if len(short) > VARIANT_SHORT_NAME_MAX:
        raise ValueError(VARIANT_SHORT_NAME_ERROR)
    return short


def _unique_slug(tenant: Tenant, model, base: str, *, exclude_pk=None) -> str:
    slug = slugify(base) or "item"
    candidate = slug
    n = 2
    qs = model.objects.filter(tenant=tenant, slug=candidate)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    while qs.exists():
        candidate = f"{slug}-{n}"
        n += 1
        qs = model.objects.filter(tenant=tenant, slug=candidate)
        if exclude_pk:
            qs = qs.exclude(pk=exclude_pk)
    return candidate


def create_category(
    *,
    tenant: Tenant,
    name: str,
    slug: str | None = None,
    sort_order: int = 0,
    print_station: str = "",
) -> Category:
    return Category.objects.create(
        tenant=tenant,
        name=name,
        slug=slug or _unique_slug(tenant, Category, name),
        sort_order=sort_order,
        print_station=(print_station or "").strip()[:32],
    )


SIZE_NAME_REPEAT = "Each size needs its own name"
SIZE_NOT_FOUND = "Size not found on this item"


def _check_size_names(names: list[str]) -> None:
    """No two sizes of one item alike, in any case ("Half" / "half")."""
    seen: set[str] = set()
    for name in names:
        key = name.strip().casefold()
        if key in seen:
            raise ValueError(SIZE_NAME_REPEAT)
        seen.add(key)


def create_menu_item(
    *,
    tenant: Tenant,
    category: Category,
    name: str,
    base_price: Decimal | None = None,
    slug: str | None = None,
    description: str = "",
    currency_code: str | None = None,
    is_veg: bool | None = None,
    tax_profile=None,
    sort_order: int = 0,
    packing_charge: Decimal | None = None,
    short_code: str | None = None,
    cooking_time: bool = True,
    cook_minutes: int | None = None,
    sizes: list[dict] | None = None,
) -> MenuItem:
    """``sizes`` (catalog.md § Sizes on the item form): ``[{name, price}]`` added in that
    order. ``base_price`` omitted → the lowest size price. Call inside a transaction when
    sizes are sent (the item and its sizes are one save)."""
    if category.tenant_id != tenant.id:
        raise ValueError("Category belongs to another tenant")
    packing_charge = _clean_packing_charge(packing_charge)
    short_code = clean_short_code(short_code)
    cook_minutes = clean_cook_minutes(cook_minutes)
    if tax_profile is not None and tax_profile.tenant_id != tenant.id:
        raise ValueError("Tax profile belongs to another tenant")
    sizes = sizes or []
    _check_size_names([s["name"] for s in sizes])
    if base_price is None:
        if not sizes:
            raise ValueError("Enter a price, or add sizes")
        base_price = min(Decimal(s["price"]) for s in sizes)
    item = MenuItem.objects.create(
        tenant=tenant,
        category=category,
        name=name,
        slug=slug or _unique_slug(tenant, MenuItem, name),
        description=description,
        base_price=base_price,
        currency_code=currency_code or tenant.currency_code,
        is_veg=is_veg,
        tax_profile=tax_profile,
        sort_order=sort_order,
        packing_charge=packing_charge,
        short_code=short_code,
        cooking_time=bool(cooking_time),
        cook_minutes=cook_minutes,
    )
    for order, size in enumerate(sizes):
        add_variant(tenant=tenant, item=item, name=size["name"], price=size["price"], sort_order=order)
    return item


def _clean_packing_charge(value) -> Decimal:
    """Per-unit packing charge (packing-charge.md): money ≥ 0, 2 dp; None → 0."""
    from decimal import ROUND_HALF_UP

    amount = Decimal(value if value is not None else 0).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if amount < 0:
        raise ValueError("Packing charge can't be negative")
    return amount


def update_category(
    *,
    tenant: Tenant,
    category: Category,
    name: str | None = None,
    sort_order: int | None = None,
    is_active: bool | None = None,
    print_station: str | None = None,
) -> Category:
    if category.tenant_id != tenant.id:
        raise ValueError("Category belongs to another tenant")
    fields: list[str] = ["updated_at"]
    if print_station is not None:
        category.print_station = print_station.strip()[:32]
        fields.append("print_station")
    if name is not None:
        category.name = name
        fields.append("name")
    if sort_order is not None:
        category.sort_order = sort_order
        fields.append("sort_order")
    if is_active is not None:
        category.is_active = is_active
        fields.append("is_active")
    category.save(update_fields=fields)
    return category


def set_print_station_categories(*, tenant: Tenant, code: str, category_ids) -> list[str]:
    """KOT section membership (print-jobs.md § Printer map): the listed categories get
    ``print_station = code`` (a category is in one section, so this moves it); *active*
    categories with ``code`` that are not listed go back to "". Returns the listed ids.
    Raises ``ValueError`` for an id that is not one of the shop's categories."""
    wanted = {str(pk) for pk in category_ids or []}
    shop = Category.objects.for_tenant(tenant)
    found = {str(pk) for pk in shop.filter(pk__in=wanted).values_list("pk", flat=True)}
    if found != wanted:
        raise ValueError("Unknown category for this shop.")
    now = timezone.now()
    shop.filter(print_station=code, is_active=True).exclude(pk__in=wanted).update(
        print_station="", updated_at=now
    )
    shop.filter(pk__in=wanted).exclude(print_station=code).update(print_station=code, updated_at=now)
    return sorted(wanted)


def set_print_station_items(*, tenant: Tenant, code: str, item_ids) -> list[str]:
    """Single items of a KOT section (print-jobs.md § KOT sections, slice 4): the listed menu
    items get ``print_station = code`` (an item is in one section, so this moves it; its own
    code wins over its category's); *active* items with ``code`` that are not listed go back
    to "". Returns the listed ids. Raises ``ValueError`` for an id that is not one of the
    shop's menu items."""
    wanted = {str(pk) for pk in item_ids or []}
    shop = MenuItem.objects.for_tenant(tenant)
    found = {str(pk) for pk in shop.filter(pk__in=wanted).values_list("pk", flat=True)}
    if found != wanted:
        raise ValueError("Unknown menu item for this shop.")
    now = timezone.now()
    shop.filter(print_station=code, is_active=True).exclude(pk__in=wanted).update(
        print_station="", updated_at=now
    )
    shop.filter(pk__in=wanted).exclude(print_station=code).update(print_station=code, updated_at=now)
    return sorted(wanted)


def clear_print_station_codes(*, tenant: Tenant, codes, items: bool = False) -> dict[str, int]:
    """Point categories (and with ``items`` menu items) routed to any of ``codes`` back at
    the default kitchen (""). Used when a KOT section goes away or the printer map retires
    a code (print-jobs.md § Printer map)."""
    codes = sorted({c for c in codes or [] if c})
    if not codes:
        return {"categories": 0, "items": 0}
    now = timezone.now()
    cats = Category.objects.for_tenant(tenant).filter(print_station__in=codes).update(
        print_station="", updated_at=now
    )
    n_items = 0
    if items:
        n_items = MenuItem.objects.for_tenant(tenant).filter(print_station__in=codes).update(
            print_station="", updated_at=now
        )
    return {"categories": cats, "items": n_items}


def deactivate_category(*, tenant: Tenant, category: Category) -> Category:
    return update_category(tenant=tenant, category=category, is_active=False)


CATEGORY_IMAGE_MAX_BYTES = 2 * 1024 * 1024  # 2 MiB
CATEGORY_IMAGE_CONTENT_TYPES = frozenset(
    {
        "image/jpeg",
        "image/png",
        "image/webp",
        "image/gif",
    }
)
# Shared catalog media rules (category + menu item)
CATALOG_IMAGE_MAX_BYTES = CATEGORY_IMAGE_MAX_BYTES
CATALOG_IMAGE_CONTENT_TYPES = CATEGORY_IMAGE_CONTENT_TYPES


def set_category_image(*, tenant: Tenant, category: Category, image) -> Category:
    if category.tenant_id != tenant.id:
        raise ValueError("Category belongs to another tenant")
    content_type = getattr(image, "content_type", "") or ""
    if content_type not in CATALOG_IMAGE_CONTENT_TYPES:
        raise ValueError("Image must be JPEG, PNG, WebP, or GIF")
    size = getattr(image, "size", None)
    if size is not None and size > CATALOG_IMAGE_MAX_BYTES:
        raise ValueError("Image must be 2 MB or smaller")
    if category.image:
        category.image.delete(save=False)
    category.image = image
    category.save(update_fields=["image", "updated_at"])
    return category


def clear_category_image(*, tenant: Tenant, category: Category) -> Category:
    if category.tenant_id != tenant.id:
        raise ValueError("Category belongs to another tenant")
    if category.image:
        category.image.delete(save=False)
        category.image = None
        category.save(update_fields=["image", "updated_at"])
    return category


def set_menu_item_image(*, tenant: Tenant, item: MenuItem, image) -> MenuItem:
    if item.tenant_id != tenant.id:
        raise ValueError("Item belongs to another tenant")
    content_type = getattr(image, "content_type", "") or ""
    if content_type not in CATALOG_IMAGE_CONTENT_TYPES:
        raise ValueError("Image must be JPEG, PNG, WebP, or GIF")
    size = getattr(image, "size", None)
    if size is not None and size > CATALOG_IMAGE_MAX_BYTES:
        raise ValueError("Image must be 2 MB or smaller")
    if item.image:
        item.image.delete(save=False)
    item.image = image
    item.save(update_fields=["image", "updated_at"])
    return item


def clear_menu_item_image(*, tenant: Tenant, item: MenuItem) -> MenuItem:
    if item.tenant_id != tenant.id:
        raise ValueError("Item belongs to another tenant")
    if item.image:
        item.image.delete(save=False)
        item.image = None
        item.save(update_fields=["image", "updated_at"])
    return item


def update_menu_item(
    *,
    tenant: Tenant,
    item: MenuItem,
    fields: dict,
) -> MenuItem:
    if item.tenant_id != tenant.id:
        raise ValueError("Item belongs to another tenant")
    update_fields: list[str] = ["updated_at"]
    if "category" in fields:
        category = fields["category"]
        if category is not None and category.tenant_id != tenant.id:
            raise ValueError("Category belongs to another tenant")
        item.category = category
        update_fields.append("category")
    if "name" in fields:
        item.name = fields["name"]
        update_fields.append("name")
    if "base_price" in fields:
        item.base_price = fields["base_price"]
        update_fields.append("base_price")
    if "description" in fields:
        item.description = fields["description"]
        update_fields.append("description")
    if "is_veg" in fields:
        item.is_veg = fields["is_veg"]
        update_fields.append("is_veg")
    if "tax_profile" in fields:
        profile = fields["tax_profile"]
        if profile is not None and profile.tenant_id != tenant.id:
            raise ValueError("Tax profile belongs to another tenant")
        item.tax_profile = profile
        update_fields.append("tax_profile")
    if "sort_order" in fields:
        item.sort_order = fields["sort_order"]
        update_fields.append("sort_order")
    if "is_active" in fields:
        item.is_active = fields["is_active"]
        update_fields.append("is_active")
    if "is_available" in fields:
        item.is_available = fields["is_available"]
        update_fields.append("is_available")
    if "print_station" in fields:
        item.print_station = (fields["print_station"] or "").strip()[:32]
        update_fields.append("print_station")
    if "packing_charge" in fields:
        item.packing_charge = _clean_packing_charge(fields["packing_charge"])
        update_fields.append("packing_charge")
    if "short_code" in fields:
        item.short_code = clean_short_code(fields["short_code"])
        update_fields.append("short_code")
    if "cooking_time" in fields:
        item.cooking_time = bool(fields["cooking_time"])
        update_fields.append("cooking_time")
    if "cook_minutes" in fields:
        item.cook_minutes = clean_cook_minutes(fields["cook_minutes"])
        update_fields.append("cook_minutes")
    if not item.is_active and item.short_code:
        # A removed item releases its code (quick-bill.md § Short codes): the admin menu no
        # longer lists it, so it must not block a new item using the same code.
        item.short_code = ""
        if "short_code" not in update_fields:
            update_fields.append("short_code")
    item.save(update_fields=update_fields)
    if fields.get("is_active") is False:
        # A removed dish stops being promoted (promote-item.md § Write); the item update is
        # the audit row.
        stop_promotion(
            tenant=tenant, item=item, user=None, reason=MenuItemPromotion.EndReason.REMOVED
        )
    return item


def deactivate_menu_item(*, tenant: Tenant, item: MenuItem) -> MenuItem:
    return update_menu_item(tenant=tenant, item=item, fields={"is_active": False})


def set_items_availability(
    *,
    tenant: Tenant,
    is_available: bool,
    item_ids: list | None = None,
    category: Category | None = None,
    all_items: bool = False,
) -> tuple[list, list]:
    """Mark active items available / not available in bulk (item-availability.md § Bulk).

    Scope is ``item_ids``, ``category`` or ``all_items`` (exactly one). Returns
    ``(scope_ids, changed_ids)``; rows already in the wanted state are not touched.
    """
    qs = MenuItem.objects.for_tenant(tenant).filter(is_active=True)
    if item_ids is not None:
        qs = qs.filter(pk__in=item_ids)
    elif category is not None:
        if category.tenant_id != tenant.id:
            raise ValueError("Category belongs to another tenant")
        qs = qs.filter(category=category)
    elif not all_items:
        raise ValueError("No availability scope")
    scope_ids = list(qs.values_list("id", flat=True))
    changed_ids = list(qs.exclude(is_available=is_available).values_list("id", flat=True))
    if changed_ids:
        # .update() skips auto_now, so bump updated_at by hand.
        MenuItem.objects.for_tenant(tenant).filter(pk__in=changed_ids).update(
            is_available=is_available, updated_at=timezone.now()
        )
    return scope_ids, changed_ids


def add_variant(
    *,
    tenant: Tenant,
    item: MenuItem,
    name: str,
    price: Decimal,
    currency_code: str | None = None,
    sort_order: int = 0,
    recipe_share: Decimal | None = None,
    short_name: str | None = None,
) -> MenuItemVariant:
    """``recipe_share`` omitted → 1 on a new size; ``short_name`` omitted → "" (bills print
    the first letter). A re-added (reactivated) size keeps its old share and short name
    unless one is sent."""
    if item.tenant_id != tenant.id:
        raise ValueError("Item belongs to another tenant")
    if recipe_share is not None:
        recipe_share = clean_recipe_share(recipe_share)
    if short_name is not None:
        short_name = clean_variant_short_name(short_name)
    name = name.strip()
    if not name:
        raise ValueError("Variant name required")
    existing = (
        MenuItemVariant.objects.for_tenant(tenant)
        .filter(item=item, name=name)
        .first()
    )
    if existing:
        if existing.is_active:
            raise ValueError("Variant name already exists on this item")
        existing.is_active = True
        existing.price = price
        existing.currency_code = currency_code or item.currency_code
        existing.sort_order = sort_order
        update_fields = ["is_active", "price", "currency_code", "sort_order", "updated_at"]
        if recipe_share is not None:
            existing.recipe_share = recipe_share
            update_fields.append("recipe_share")
        if short_name is not None:
            existing.short_name = short_name
            update_fields.append("short_name")
        existing.save(update_fields=update_fields)
        return existing
    return MenuItemVariant.objects.create(
        tenant=tenant,
        item=item,
        name=name,
        short_name=short_name or "",
        price=price,
        currency_code=currency_code or item.currency_code,
        sort_order=sort_order,
        recipe_share=recipe_share if recipe_share is not None else Decimal("1"),
    )


def update_variant(
    *,
    tenant: Tenant,
    variant: MenuItemVariant,
    fields: dict,
) -> MenuItemVariant:
    if variant.tenant_id != tenant.id:
        raise ValueError("Variant belongs to another tenant")
    update_fields: list[str] = ["updated_at"]
    if "name" in fields:
        name = (fields["name"] or "").strip()
        if not name:
            raise ValueError("Variant name required")
        clash = (
            MenuItemVariant.objects.for_tenant(tenant)
            .filter(item_id=variant.item_id, name=name, is_active=True)
            .exclude(pk=variant.pk)
            .exists()
        )
        if clash:
            raise ValueError("Variant name already exists on this item")
        variant.name = name
        update_fields.append("name")
    if "price" in fields:
        variant.price = fields["price"]
        update_fields.append("price")
    if "sort_order" in fields:
        variant.sort_order = fields["sort_order"]
        update_fields.append("sort_order")
    if "is_active" in fields:
        variant.is_active = fields["is_active"]
        update_fields.append("is_active")
    if "recipe_share" in fields:
        variant.recipe_share = clean_recipe_share(fields["recipe_share"])
        update_fields.append("recipe_share")
    if "short_name" in fields:
        variant.short_name = clean_variant_short_name(fields["short_name"])
        update_fields.append("short_name")
    variant.save(update_fields=update_fields)
    return variant


def deactivate_variant(*, tenant: Tenant, variant: MenuItemVariant) -> MenuItemVariant:
    return update_variant(tenant=tenant, variant=variant, fields={"is_active": False})


def set_item_sizes(*, tenant: Tenant, item: MenuItem, sizes: list[dict]) -> None:
    """The item form's whole size list (catalog.md § API, PATCH ``variants``), in order:
    ``{id, price}`` keeps that active size (new price; name, short name and share kept),
    ``{name, price}`` adds one (``add_variant``: a removed size with that name comes back),
    an active size left out is removed (soft). The base price is not touched. Call inside
    a transaction."""
    if item.tenant_id != tenant.id:
        raise ValueError("Item belongs to another tenant")
    active = {
        v.id: v
        for v in MenuItemVariant.objects.for_tenant(tenant)
        .select_for_update()
        .filter(item=item, is_active=True)
    }
    kept = [s["id"] for s in sizes if s.get("id")]
    if len(set(kept)) != len(kept) or any(vid not in active for vid in kept):
        raise ValueError(SIZE_NOT_FOUND)
    _check_size_names([active[s["id"]].name if s.get("id") else s["name"] for s in sizes])
    # Removed first, so a new row can bring back a size of the same name.
    for vid, variant in active.items():
        if vid not in kept:
            update_variant(tenant=tenant, variant=variant, fields={"is_active": False})
    for order, size in enumerate(sizes):
        if not size.get("id"):
            add_variant(tenant=tenant, item=item, name=size["name"], price=size["price"], sort_order=order)
            continue
        variant = active[size["id"]]
        fields: dict = {}
        if variant.price != size["price"]:
            fields["price"] = size["price"]
        if variant.sort_order != order:
            fields["sort_order"] = order
        if fields:
            update_variant(tenant=tenant, variant=variant, fields=fields)


def seed_sample_menu(tenant: Tenant) -> Category:
    """Small demo menu for trial onboarding."""
    from apps.core.category_seed_images import ensure_category_seed_image

    starters = create_category(tenant=tenant, name="Starters", sort_order=1)
    mains = create_category(tenant=tenant, name="Mains", sort_order=2)
    ensure_category_seed_image(starters)
    ensure_category_seed_image(mains)
    create_menu_item(
        tenant=tenant,
        category=starters,
        name="Masala Peanuts",
        base_price=Decimal("80.00"),
        is_veg=True,
        sort_order=1,
    )
    biryani = create_menu_item(
        tenant=tenant,
        category=mains,
        name="Chicken Biryani",
        base_price=Decimal("220.00"),
        is_veg=False,
        sort_order=1,
    )
    add_variant(
        tenant=tenant, item=biryani, name="Half", price=Decimal("140.00"), sort_order=1
    )
    add_variant(
        tenant=tenant, item=biryani, name="Full", price=Decimal("220.00"), sort_order=2
    )
    return starters
