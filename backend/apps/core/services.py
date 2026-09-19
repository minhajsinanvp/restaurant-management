"""Write-side business logic for core (keep views thin)."""
from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from apps.core.login_names import login_name_from_email, normalize_login_name
from apps.core.models import Plan, PlanFeature, Tenant, User
from apps.core.demo_seed import seed_kerala_cafe


def provision_trial_tenant(
    *,
    slug: str,
    name: str,
    owner_email: str,
    password: str,
    owner_username: str = "",
) -> Tenant:
    """Create trial tenant + owner. Seeds Kerala cafe demo data."""
    from apps.core.tenant_host import is_reserved_slug

    if is_reserved_slug(slug):
        raise ValueError(f"Shop code '{slug}' is reserved")
    plan, _ = Plan.objects.get_or_create(
        code="pro_trial",
        defaults={"name": "Pro Trial"},
    )
    for key in (
        "tenant.branches",
        "billing.pos",
        "tables.floor",
        "orders.kds",
    ):
        PlanFeature.objects.get_or_create(
            plan=plan,
            feature_key=key,
            defaults={"enabled": True},
        )
    tenant = Tenant.objects.create(
        slug=slug,
        name=name,
        status=Tenant.Status.TRIAL,
        plan=plan,
        trial_ends_at=timezone.now() + timedelta(days=14),
    )
    from apps.printjobs.tokens import ensure_print_agent_token

    ensure_print_agent_token(tenant)
    login_name = normalize_login_name(owner_username) if owner_username else login_name_from_email(owner_email)
    User.objects.create_user(
        email=owner_email,
        password=password,
        tenant=tenant,
        role=User.Role.OWNER,
        login_name=login_name,
        is_staff=True,
    )
    from apps.core.branch_services import ensure_default_branch

    ensure_default_branch(tenant=tenant)
    from apps.core.tax_services import seed_tax_profiles

    seed_tax_profiles(tenant)
    seed_kerala_cafe(tenant)
    return tenant


PLATFORM_SLUG = "platform"
PLATFORM_SLUGS = ("platform", "danvelo")


def ensure_platform_tenant() -> Tenant:
    """MeelMate ops tenant — not a cafe trial."""
    plan, _ = Plan.objects.get_or_create(
        code="enterprise",
        defaults={"name": "Enterprise"},
    )
    tenant = Tenant.objects.filter(slug__in=PLATFORM_SLUGS).first()
    if tenant is None:
        tenant = Tenant.objects.create(
            slug=PLATFORM_SLUG,
            name="MeelMate",
            status=Tenant.Status.ACTIVE,
            plan=plan,
            trial_ends_at=None,
        )
    elif tenant.name != "MeelMate":
        tenant.name = "MeelMate"
        tenant.save(update_fields=["name"])
    return tenant


def generate_owner_password() -> str:
    import secrets
    import string

    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(12))
