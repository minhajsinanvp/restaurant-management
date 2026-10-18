"""Apply a client pack (menu, kitchen notes, public page, blank profile fields) to a shop.

shop-page.md § Seed packs. Idempotent and owner-safe by default: rows that already exist
(same slug / variant name / note text) are left as the owner has them. ``update_existing``
rewrites the pack's own items (price, description, variants) and reactivates them.
"""
from __future__ import annotations

from decimal import Decimal

from django.db import transaction
from django.utils.text import slugify

from apps.catalog.models import Category, MenuItem, MenuItemVariant
from apps.catalog.services import add_variant, create_category, create_menu_item
from apps.core.branch_services import ensure_default_branch
from apps.core.demo_seed import clear_kerala_cafe
from apps.core.models import Tenant
from apps.core.shop_page import PAGE_DEFAULTS, apply_page_update, clean_page_update
from apps.core.shop_profile import update_shop_profile
from apps.core.tax_services import seed_tax_profiles


def pack_slugs(pack: dict) -> tuple[set[str], set[str]]:
    """(category slugs, item slugs) a pack owns."""
    cats = {slugify(c["name"]) for c in pack["categories"]}
    items = {slugify(row[0]) for c in pack["categories"] for row in c["items"]}
    return cats, items


def _upsert_category(tenant: Tenant, name: str, sort_order: int, update: bool, counts: dict):
    slug = slugify(name)
    cat = Category.objects.for_tenant(tenant).filter(slug=slug).first()
    if cat is None:
        counts["categories_added"] += 1
        return create_category(tenant=tenant, name=name, slug=slug, sort_order=sort_order)
    if update:
        cat.is_active = True
        cat.name = name
        cat.sort_order = sort_order
        cat.save(update_fields=["is_active", "name", "sort_order", "updated_at"])
        counts["categories_updated"] += 1
    return cat


def _upsert_item(tenant: Tenant, category, row: tuple, sort_order: int, update: bool, counts):
    name, price, veg, description, variants = row
    slug = slugify(name)
    item = MenuItem.objects.for_tenant(tenant).filter(slug=slug).first()
    if item is None:
        item = create_menu_item(
            tenant=tenant,
            category=category,
            name=name,
            slug=slug,
            base_price=Decimal(price),
            is_veg=veg,
            sort_order=sort_order,
            description=description,
        )
        counts["items_added"] += 1
    elif update:
        item.category = category
        item.name = name
        item.base_price = Decimal(price)
        item.is_veg = veg
        item.sort_order = sort_order
        item.description = description
        item.is_active = True
        item.save(
            update_fields=[
                "category",
                "name",
                "base_price",
                "is_veg",
                "sort_order",
                "description",
                "is_active",
                "updated_at",
            ]
        )
        counts["items_updated"] += 1
    else:
        return  # the owner's row wins
    wanted = [v[0] for v in variants or []]
    for i, (vname, vprice) in enumerate(variants or [], start=1):
        existing = MenuItemVariant.objects.for_tenant(tenant).filter(item=item, name=vname).first()
        if existing is None:
            add_variant(tenant=tenant, item=item, name=vname, price=Decimal(vprice), sort_order=i)
            counts["variants_added"] += 1
        else:
            existing.price = Decimal(vprice)
            existing.sort_order = i
            existing.is_active = True
            existing.save(update_fields=["price", "sort_order", "is_active", "updated_at"])
    if update:
        counts["variants_removed"] += (
            MenuItemVariant.objects.for_tenant(tenant)
            .filter(item=item, is_active=True)
            .exclude(name__in=wanted)
            .update(is_active=False)
        )


def _seed_kitchen_notes(tenant: Tenant, notes: list, cats_by_name: dict) -> int:
    from apps.catalog.kitchen_note_services import KitchenNoteError, create_kitchen_note
    from apps.catalog.models import KITCHEN_NOTE_MAX_ACTIVE, KitchenNote

    added = 0
    for text, names in notes:
        if KitchenNote.objects.for_tenant(tenant).filter(text__iexact=text).exists():
            continue
        if (
            KitchenNote.objects.for_tenant(tenant).filter(is_active=True).count()
            >= KITCHEN_NOTE_MAX_ACTIVE
        ):
            break
        ids = [cats_by_name[n].id for n in names if n in cats_by_name]
        if names and not ids:
            continue  # a scoped note without its categories would show on every item
        try:
            create_kitchen_note(tenant=tenant, text=text, category_ids=ids)
        except KitchenNoteError:
            continue
        added += 1
    return added


def _fill_profile(tenant: Tenant, profile: dict) -> list[str]:
    blank = {k: v for k, v in profile.items() if not (getattr(tenant, k, "") or "").strip()}
    if "state_code" in blank and tenant.gstin:
        blank.pop("state_code")  # the GSTIN decides the state
    if blank:
        update_shop_profile(tenant=tenant, data=blank)
    return sorted(blank)


@transaction.atomic
def apply_shop_pack(
    tenant: Tenant,
    pack: dict,
    *,
    keep_demo: bool = False,
    update_existing: bool = False,
    overwrite_page: bool = False,
) -> dict:
    counts = {
        "categories_added": 0,
        "categories_updated": 0,
        "items_added": 0,
        "items_updated": 0,
        "variants_added": 0,
        "variants_removed": 0,
    }
    summary: dict = {"demo_cleared": None}
    if not keep_demo:
        summary["demo_cleared"] = clear_kerala_cafe(tenant, keep_tables=True)

    ensure_default_branch(tenant=tenant)
    seed_tax_profiles(tenant)

    cats_by_name = {}
    for ci, spec in enumerate(pack["categories"], start=1):
        cat = _upsert_category(tenant, spec["name"], ci, update_existing, counts)
        cats_by_name[spec["name"]] = cat
        for ii, row in enumerate(spec["items"], start=1):
            _upsert_item(tenant, cat, row, ii, update_existing, counts)
    summary.update(counts)
    summary["kitchen_notes_added"] = _seed_kitchen_notes(
        tenant, pack.get("kitchen_notes", []), cats_by_name
    )

    page = pack.get("page") or {}
    stored = tenant.public_page if isinstance(tenant.public_page, dict) else {}
    summary["page_set"] = []
    if page and (overwrite_page or not stored):
        cleaned = clean_page_update({k: v for k, v in page.items() if k in PAGE_DEFAULTS})
        summary["page_set"] = sorted(apply_page_update(tenant, cleaned))
    summary["profile_filled"] = _fill_profile(tenant, pack.get("profile") or {})

    _cat_slugs, item_slugs = pack_slugs(pack)
    summary["menu_items_active"] = (
        MenuItem.objects.for_tenant(tenant).filter(slug__in=item_slugs, is_active=True).count()
    )
    return summary
