"""Read/query helpers for core."""
from __future__ import annotations

from apps.core.models import PlanFeature, Tenant


def list_enabled_features(tenant: Tenant) -> list[str]:
    if not tenant.plan_id:
        return []
    return list(
        PlanFeature.objects.filter(plan_id=tenant.plan_id, enabled=True).values_list(
            "feature_key", flat=True
        )
    )
