"""Write-side business logic for core (keep views thin)."""
from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.core.login_names import login_name_from_email, normalize_login_name
from apps.core.models import Plan, PlanFeature, Tenant, User
from apps.core.demo_seed import seed_kerala_cafe
from apps.core.plan_modules import (
    ALL_MODULE_KEYS,
    DEFAULT_TRIAL_DAYS,
    PRESET_SMALL,
    catalog_payload,
    features_for_preset,
    infer_preset,
    parse_trial_days,
    resolve_features,
)


def _plan_code_for_slug(slug: str) -> str:
    return f"shop_{slug}"[:64]


def apply_plan_features(plan: Plan, enabled: set[str]) -> None:
    """Upsert all catalog keys; enable only those in `enabled`."""
    selected = resolve_features(enabled)
    for key in ALL_MODULE_KEYS:
        PlanFeature.objects.update_or_create(
            plan=plan,
            feature_key=key,
            defaults={"enabled": key in selected},
        )


def create_shop_plan(*, slug: str, name: str, enabled: set[str]) -> Plan:
    plan, _ = Plan.objects.get_or_create(
        code=_plan_code_for_slug(slug),
        defaults={"name": f"{name} plan"},
    )
    if plan.name != f"{name} plan":
        plan.name = f"{name} plan"
        plan.save(update_fields=["name"])
    apply_plan_features(plan, enabled)
    return plan


def fork_tenant_plan_if_shared(tenant: Tenant) -> Plan:
    """Ensure tenant has a dedicated plan (fork shared pro_trial / enterprise)."""
    plan = tenant.plan
    expected = _plan_code_for_slug(tenant.slug)
    if plan is not None and plan.code == expected:
        return plan

    enabled: set[str] = set()
    if plan is not None:
        enabled = set(
            plan.features.filter(enabled=True).values_list("feature_key", flat=True)
        )
    if not enabled:
        enabled = features_for_preset(PRESET_SMALL)

    new_plan = create_shop_plan(slug=tenant.slug, name=tenant.name, enabled=enabled)
    if tenant.plan_id != new_plan.id:
        tenant.plan = new_plan
        tenant.save(update_fields=["plan"])
    return new_plan


def list_tenant_feature_keys(tenant: Tenant) -> list[str]:
    if not tenant.plan_id:
        return []
    return sorted(
        tenant.plan.features.filter(
            enabled=True, feature_key__in=ALL_MODULE_KEYS
        ).values_list("feature_key", flat=True)
    )


def tenant_features_payload(tenant: Tenant) -> dict:
    enabled = list_tenant_feature_keys(tenant)
    return {
        "preset": infer_preset(enabled),
        "features": enabled,
        "catalog": catalog_payload(),
        "modules": [
            {**row, "enabled": row["key"] in enabled} for row in catalog_payload()
        ],
    }


def set_tenant_features(tenant: Tenant, enabled: set[str]) -> dict:
    plan = fork_tenant_plan_if_shared(tenant)
    apply_plan_features(plan, enabled)
    tenant.refresh_from_db()
    return tenant_features_payload(tenant)


def set_tenant_trial_days(tenant: Tenant, trial_days: int) -> Tenant:
    days = parse_trial_days(trial_days)
    tenant.trial_ends_at = timezone.now() + timedelta(days=days)
    if tenant.status == Tenant.Status.EXPIRED and days > 0:
        tenant.status = Tenant.Status.TRIAL
        tenant.save(update_fields=["trial_ends_at", "status"])
    else:
        tenant.save(update_fields=["trial_ends_at"])
    return tenant


def provision_trial_tenant(
    *,
    slug: str,
    name: str,
    owner_email: str,
    password: str,
    owner_username: str = "",
    preset: str = PRESET_SMALL,
    features: set[str] | None = None,
    trial_days: int = DEFAULT_TRIAL_DAYS,
) -> Tenant:
    """Create trial tenant + owner. Seeds Kerala cafe demo data."""
    from apps.core.tenant_host import is_reserved_slug

    if is_reserved_slug(slug):
        raise ValueError(f"Shop code '{slug}' is reserved")

    days = parse_trial_days(trial_days)
    if features is None:
        enabled = features_for_preset(preset) if preset in (
            "small",
            "big",
        ) else features_for_preset(PRESET_SMALL)
    else:
        enabled = resolve_features(features)

    with transaction.atomic():
        plan = create_shop_plan(slug=slug, name=name, enabled=enabled)
        tenant = Tenant.objects.create(
            slug=slug,
            name=name,
            status=Tenant.Status.TRIAL,
            plan=plan,
            trial_ends_at=timezone.now() + timedelta(days=days),
        )
        from apps.printjobs.tokens import ensure_print_agent_token

        ensure_print_agent_token(tenant)
        login_name = (
            normalize_login_name(owner_username)
            if owner_username
            else login_name_from_email(owner_email)
        )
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
