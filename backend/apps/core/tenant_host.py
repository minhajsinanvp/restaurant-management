"""Resolve tenant slug from Host subdomain (e.g. cafeshop.meelmate.in)."""
from __future__ import annotations

from django.conf import settings

# Labels that must never be cafe shop codes / tenant subdomains.
RESERVED_SUBDOMAINS = frozenset(
    {
        "www",
        "api",
        "pos",
        "admin",
        "kds",
        "superadmin",
        "mail",
        "smtp",
        "ftp",
        "cdn",
        "static",
        "assets",
        "app",
        "staging",
        "dev",
        "test",
        "platform",
        "danvelo",
        "meelmate",
    }
)

TENANT_REQUIRED_MESSAGE = (
    "Shop host (e.g. cafeshop.meelmate.in) or X-Tenant-Slug header required"
)


def tenant_base_domain() -> str:
    return getattr(settings, "TENANT_BASE_DOMAIN", "meelmate.in").lower().strip(".")


def is_reserved_slug(slug: str) -> bool:
    return slug.lower().strip() in RESERVED_SUBDOMAINS


def slug_from_host(host: str | None, *, base_domain: str | None = None) -> str | None:
    """
    Extract tenant slug from Host if it is ``{slug}.{base_domain}``.

    Returns None for apex, www, reserved labels, localhost, or bare IPs.
    """
    if not host:
        return None
    host = host.split(":")[0].strip().lower()
    if not host or host in ("localhost", "127.0.0.1"):
        return None

    base = (base_domain or tenant_base_domain()).lower().strip(".")
    suffix = f".{base}"
    if host == base or not host.endswith(suffix):
        return None

    label = host[: -len(suffix)]
    if not label or "." in label:
        # Multi-level like a.b.meelmate.in — not a single cafe slug
        return None
    if is_reserved_slug(label):
        return None
    return label
