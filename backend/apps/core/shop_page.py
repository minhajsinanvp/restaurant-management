"""Shop public landing page — docs/v2/types/shop-page.md.

``Tenant.public_page`` holds the page settings (JSON, every key optional). ``page_settings``
fills the defaults, ``clean_page_update`` validates a PATCH, ``public_page_payload`` builds the
anonymous ``GET /public/shop-page/`` response from the live catalog.
"""
from __future__ import annotations

import re

from django.db.models import Prefetch

from apps.catalog.models import Category, MenuItem, MenuItemVariant
from apps.core.models import Tenant

PAGE_DEFAULTS: dict = {
    "enabled": False,
    "tagline": "",
    "about": "",
    "hours": "",
    "instagram": "",
    "maps_url": "",
    "show_prices": True,
    "accent": "",
}

_TEXT_MAX = {"tagline": 120, "about": 600, "hours": 80, "maps_url": 500}
_BOOL_KEYS = ("enabled", "show_prices")
_HANDLE_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
_INSTAGRAM_URL_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?instagram\.com/([^/?#]+)/?(?:[?#].*)?$", re.IGNORECASE
)
_ACCENT_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


class PageValidationError(ValueError):
    """Per-key messages, keyed ``public_page.<key>`` for the settings form."""

    def __init__(self, errors: dict[str, str]):
        self.errors = errors
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))


def page_settings(tenant: Tenant) -> dict:
    """Stored page settings with every default filled in (unknown stored keys dropped)."""
    stored = tenant.public_page if isinstance(tenant.public_page, dict) else {}
    return {key: stored.get(key, default) for key, default in PAGE_DEFAULTS.items()}


def _clean_instagram(raw: str) -> str:
    value = raw.strip()
    match = _INSTAGRAM_URL_RE.match(value)
    if match:
        value = match.group(1)
    value = value.lstrip("@")
    if value and not _HANDLE_RE.match(value):
        raise ValueError("Instagram handle: letters, numbers, . and _ only (max 30)")
    return value


def clean_page_update(data) -> dict:
    """Validate a partial ``public_page`` PATCH body → cleaned subset of keys."""
    if not isinstance(data, dict):
        raise PageValidationError({"public_page": "Must be an object"})
    errors: dict[str, str] = {}
    cleaned: dict = {}
    for key, raw in data.items():
        field = f"public_page.{key}"
        if key not in PAGE_DEFAULTS:
            errors[field] = "Unknown setting"
            continue
        if key in _BOOL_KEYS:
            if not isinstance(raw, bool):
                errors[field] = "Must be true or false"
                continue
            cleaned[key] = raw
            continue
        if raw is None:
            raw = ""
        if not isinstance(raw, str):
            errors[field] = "Must be text"
            continue
        value = raw.strip()
        if key == "instagram":
            try:
                cleaned[key] = _clean_instagram(value)
            except ValueError as exc:
                errors[field] = str(exc)
            continue
        if key == "accent":
            if value and not _ACCENT_RE.match(value):
                errors[field] = "Colour must look like #7A3E1D"
                continue
            cleaned[key] = value.upper()
            continue
        max_len = _TEXT_MAX[key]
        if len(value) > max_len:
            errors[field] = f"Max {max_len} characters"
            continue
        if key == "maps_url" and value and not value.lower().startswith("https://"):
            errors[field] = "Map link must start with https://"
            continue
        cleaned[key] = value
    if errors:
        raise PageValidationError(errors)
    return cleaned


def apply_page_update(tenant: Tenant, cleaned: dict) -> dict[str, dict]:
    """Merge cleaned keys into ``tenant.public_page`` and save. Returns ``{key: {from, to}}``
    for the keys that changed (empty dict = nothing saved)."""
    before = page_settings(tenant)
    changed = {
        key: {"from": before[key], "to": value}
        for key, value in cleaned.items()
        if before[key] != value
    }
    if changed:
        stored = dict(tenant.public_page) if isinstance(tenant.public_page, dict) else {}
        stored.update({key: diff["to"] for key, diff in changed.items()})
        tenant.public_page = stored
        tenant.save(update_fields=["public_page"])
    return changed


def is_page_published(tenant: Tenant) -> bool:
    return bool(page_settings(tenant)["enabled"]) and tenant.status != Tenant.Status.SUSPENDED


def _media_url(request, field) -> str | None:
    if not field:
        return None
    try:
        url = field.url
    except ValueError:
        return None
    return request.build_absolute_uri(url) if request is not None else url


def _menu(tenant: Tenant, request, show_prices: bool) -> list[dict]:
    variants = MenuItemVariant.objects.filter(is_active=True).order_by("sort_order", "name")
    items = (
        MenuItem.objects.for_tenant(tenant)
        .filter(is_active=True)
        .order_by("sort_order", "name")
        .prefetch_related(Prefetch("variants", queryset=variants, to_attr="active_variants"))
    )
    categories = (
        Category.objects.for_tenant(tenant)
        .filter(is_active=True)
        .order_by("sort_order", "name")
        .prefetch_related(Prefetch("items", queryset=items, to_attr="active_items"))
    )

    def money(value) -> str | None:
        return f"{value:.2f}" if show_prices else None

    out: list[dict] = []
    for category in categories:
        if not category.active_items:
            continue
        out.append(
            {
                "slug": category.slug,
                "name": category.name,
                "items": [
                    {
                        "slug": item.slug,
                        "name": item.name,
                        "description": item.description,
                        "is_veg": item.is_veg,
                        "price": money(item.base_price),
                        "variants": [
                            {"name": v.name, "price": money(v.price)}
                            for v in item.active_variants
                        ],
                        "image_url": _media_url(request, item.image),
                    }
                    for item in category.active_items
                ],
            }
        )
    return out


def public_page_payload(tenant: Tenant, request=None) -> dict:
    from apps.core.shop_profile import _tenant_address_lines

    page = page_settings(tenant)
    handle = page["instagram"] or None
    return {
        "slug": tenant.slug,
        "name": tenant.name,
        "tagline": page["tagline"],
        "about": page["about"],
        "hours": page["hours"],
        "instagram_handle": handle,
        "instagram_url": f"https://www.instagram.com/{handle}/" if handle else None,
        "maps_url": page["maps_url"] or None,
        "phone": tenant.phone or "",
        "address_lines": _tenant_address_lines(tenant),
        "fssai_license": tenant.fssai_license or "",
        "currency_code": tenant.currency_code,
        "accent": page["accent"] or None,
        "show_prices": bool(page["show_prices"]),
        # Menu switched off (plan-modules.md): the page shows no menu, not an error.
        "categories": _menu(tenant, request, bool(page["show_prices"]))
        if tenant.has_feature("catalog.menu")
        else [],
    }
