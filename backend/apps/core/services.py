"""Write-side business logic for core (keep views thin)."""
from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from apps.core.models import Plan, Tenant, User
from apps.catalog.services import seed_sample_menu


def provision_trial_tenant(*, slug: str, name: str, owner_email: str, password: str) -> Tenant:
    """Create trial tenant + owner. Seeds a tiny sample menu."""
    plan, _ = Plan.objects.get_or_create(
        code="pro_trial",
        defaults={"name": "Pro Trial"},
    )
    tenant = Tenant.objects.create(
        slug=slug,
        name=name,
        status=Tenant.Status.TRIAL,
        plan=plan,
        trial_ends_at=timezone.now() + timedelta(days=14),
    )
    User.objects.create_user(
        email=owner_email,
        password=password,
        tenant=tenant,
        role=User.Role.OWNER,
        is_staff=True,
    )
    seed_sample_menu(tenant)
    from apps.core.tax_services import seed_tax_profiles

    seed_tax_profiles(tenant)
    return tenant
