from __future__ import annotations

from decimal import Decimal

from django.utils.text import slugify

from apps.catalog.models import Category, MenuItem, MenuItemVariant
from apps.core.models import Tenant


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
) -> Category:
    return Category.objects.create(
        tenant=tenant,
        name=name,
        slug=slug or _unique_slug(tenant, Category, name),
        sort_order=sort_order,
    )


def create_menu_item(
    *,
    tenant: Tenant,
    category: Category,
    name: str,
    base_price: Decimal,
    slug: str | None = None,
    description: str = "",
    currency_code: str | None = None,
    is_veg: bool | None = None,
    sort_order: int = 0,
) -> MenuItem:
    if category.tenant_id != tenant.id:
        raise ValueError("Category belongs to another tenant")
    return MenuItem.objects.create(
        tenant=tenant,
        category=category,
        name=name,
        slug=slug or _unique_slug(tenant, MenuItem, name),
        description=description,
        base_price=base_price,
        currency_code=currency_code or tenant.currency_code,
        is_veg=is_veg,
        sort_order=sort_order,
    )


def add_variant(
    *,
    tenant: Tenant,
    item: MenuItem,
    name: str,
    price: Decimal,
    currency_code: str | None = None,
    sort_order: int = 0,
) -> MenuItemVariant:
    if item.tenant_id != tenant.id:
        raise ValueError("Item belongs to another tenant")
    return MenuItemVariant.objects.create(
        tenant=tenant,
        item=item,
        name=name,
        price=price,
        currency_code=currency_code or item.currency_code,
        sort_order=sort_order,
    )


def seed_sample_menu(tenant: Tenant) -> Category:
    """Small demo menu for trial onboarding."""
    starters = create_category(tenant=tenant, name="Starters", sort_order=1)
    mains = create_category(tenant=tenant, name="Mains", sort_order=2)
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
