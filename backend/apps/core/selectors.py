"""Read/query helpers for core."""
from __future__ import annotations

from apps.core.models import Tenant
from apps.core.plan_modules import MODULE_BY_KEY


def list_enabled_features(tenant: Tenant) -> list[str]:
    """Enabled catalog keys of the shop's plan, sorted; stray / retired keys left out.
    Uses the per-instance cache (``Tenant.enabled_feature_keys``)."""
    return sorted(k for k in tenant.enabled_feature_keys() if k in MODULE_BY_KEY)
