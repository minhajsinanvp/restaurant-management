"""Read helpers for catalog."""
from __future__ import annotations

from uuid import UUID

from django.db.models import Prefetch

from apps.catalog.models import Category, MenuItem, MenuItemVariant
from apps.core.models import Tenant


def list_categories(tenant: Tenant, *, active_only: bool = True):
    qs = Category.objects.for_tenant(tenant)
    if active_only:
        qs = qs.filter(is_active=True)
    return qs


def _active_variants_prefetch():
    return Prefetch(
        "variants",
        queryset=MenuItemVariant.objects.filter(is_active=True).order_by(
            "sort_order", "name"
        ),
    )


def list_menu_items(
    tenant: Tenant,
    *,
    category_id: UUID | str | None = None,
    active_only: bool = True,
):
    qs = (
        MenuItem.objects.for_tenant(tenant)
        .select_related("category")
        .prefetch_related(_active_variants_prefetch())
    )
    if active_only:
        qs = qs.filter(is_active=True)
    if category_id:
        qs = qs.filter(category_id=category_id)
    return qs


def get_category(tenant: Tenant, category_id: UUID) -> Category | None:
    return Category.objects.for_tenant(tenant).filter(pk=category_id).first()


def get_menu_item(tenant: Tenant, item_id: UUID) -> MenuItem | None:
    return (
        MenuItem.objects.for_tenant(tenant)
        .select_related("category")
        .prefetch_related(_active_variants_prefetch())
        .filter(pk=item_id)
        .first()
    )


def get_variant(tenant: Tenant, variant_id: UUID) -> MenuItemVariant | None:
    return (
        MenuItemVariant.objects.for_tenant(tenant)
        .select_related("item")
        .filter(pk=variant_id)
        .first()
    )
