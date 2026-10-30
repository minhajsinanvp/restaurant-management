"""Write-side business logic for core (keep views thin)."""
from __future__ import annotations

from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone

from apps.core.login_names import login_name_from_email, normalize_login_name
from apps.core.models import Plan, PlanFeature, Tenant, User
from apps.core.demo_seed import seed_kerala_cafe
from apps.core.plan_modules import (
    ALL_MODULE_KEYS,
    DEFAULT_PRESET,
    DEFAULT_TRIAL_DAYS,
    PRESET_RESTAURANT,
    catalog_payload,
    describe_preset,
    diff_features,
    features_for_preset,
    infer_preset,
    normalize_preset,
    ordered,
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
        enabled = features_for_preset(DEFAULT_PRESET)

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
        "describe": describe_preset(enabled),
        "features": enabled,
        "catalog": catalog_payload(),
        "modules": [
            {**row, "enabled": row["key"] in enabled} for row in catalog_payload()
        ],
    }


def set_tenant_features(tenant: Tenant, enabled: set[str]) -> dict:
    plan = fork_tenant_plan_if_shared(tenant)
    apply_plan_features(plan, enabled)
    tenant.refresh_from_db()  # also drops the has_feature cache (Tenant.refresh_from_db)
    return tenant_features_payload(tenant)


class ModuleChangeBlocked(Exception):
    """A stop-first rule applies (409 ``module_blocked``, plan-modules.md)."""

    def __init__(self, blockers: list[dict]):
        super().__init__(blockers[0]["message"] if blockers else "Module change blocked")
        self.blockers = blockers


class CoreConfirmRequired(Exception):
    """A core switch turns off without ``confirm_core_off`` (400 ``core_confirm_required``)."""

    def __init__(self, core_off: list[str]):
        from apps.core.plan_modules import MODULE_BY_KEY

        labels = ", ".join(MODULE_BY_KEY[k].label for k in core_off)
        super().__init__(
            f"Turning off {labels} is not recommended: these run a basic shop. "
            "Send confirm_core_off to do it anyway."
        )
        self.core_off = core_off


def preview_tenant_features(tenant: Tenant, after: set[str]) -> dict:
    """What saving ``after`` would do (POST …/features/preview/). Nothing is saved."""
    from apps.core.module_checks import blockers_for, counts_for, notes_for
    from apps.core.plan_modules import MODULE_BY_KEY

    before = list_tenant_feature_keys(tenant)
    after = resolve_features(after)
    diff = diff_features(before, after)

    def screens(keys):
        return [
            {
                "key": k,
                "label": MODULE_BY_KEY[k].label,
                "affects": list(MODULE_BY_KEY[k].affects),
            }
            for k in keys
        ]

    blockers = blockers_for(tenant, diff["turn_off"], diff["turn_on"])
    return {
        "before": ordered(before),
        "after": ordered(after),
        **diff,
        "describe": describe_preset(after),
        "screens_off": screens(diff["turn_off"]),
        "screens_on": screens(diff["turn_on"]),
        "blockers": blockers,
        "notes": notes_for(diff["turn_off"], diff["turn_on"], after),
        "counts": counts_for(tenant, diff["turn_off"]),
        "can_save": not blockers,
        "needs_core_confirm": bool(diff["core_off"]),
    }


def change_tenant_features(
    tenant: Tenant,
    after: set[str],
    *,
    confirm_core_off: bool = False,
    actor: User | None = None,
    request_id: str = "",
    reason: str = "",
) -> dict:
    """Save a shop's switches (PATCH …/features/): stop-first checks, core confirm, then
    the plan write and AuditLog ``plan.modules.update`` in one transaction.

    Raises ``ModuleChangeBlocked`` / ``CoreConfirmRequired``. A save that changes nothing
    writes no audit row. ``reason`` (e.g. ``"modules_apply_presets"``) goes into the audit
    payload when given.
    """
    from apps.audit.services import record_audit
    from apps.core.module_checks import blockers_for

    with transaction.atomic():
        # One switch change per shop at a time; checks and write see the same state.
        tenant = Tenant.objects.select_for_update().get(id=tenant.id)
        before = list_tenant_feature_keys(tenant)
        after = resolve_features(after)
        diff = diff_features(before, after)
        blockers = blockers_for(tenant, diff["turn_off"], diff["turn_on"])
        if blockers:
            raise ModuleChangeBlocked(blockers)
        if diff["core_off"] and not confirm_core_off:
            raise CoreConfirmRequired(diff["core_off"])
        payload = set_tenant_features(tenant, after)
        if diff["turn_on"] or diff["turn_off"]:
            record_audit(
                action="plan.modules.update",
                tenant=tenant,
                actor=actor,
                object_type="Tenant",
                object_id=str(tenant.id),
                request_id=request_id,
                payload={
                    "before": ordered(before),
                    "after": ordered(after),
                    "turn_on": diff["turn_on"],
                    "turn_off": diff["turn_off"],
                    "preset": payload["preset"],
                    **({"reason": reason} if reason else {}),
                },
            )
    return payload


def enable_tenant_feature(tenant: Tenant, key: str) -> bool:
    """Switch one module on, keeping the rest (parents cascade in, plan-modules.md).

    ``False`` when it is already on, the key is unknown, or the shop has no plan (no plan =
    no modules; leave that to superadmin rather than inventing a preset).
    """
    if key not in ALL_MODULE_KEYS or not tenant.plan_id:
        return False
    current = set(list_tenant_feature_keys(tenant))
    if key in current:
        return False
    with transaction.atomic():
        set_tenant_features(tenant, current | {key})
    return True


def _whole_days_left(ends_at) -> int | None:
    """Days left rounded up, like the ops shop payload's ``days_left``."""
    import math

    if ends_at is None:
        return None
    return max(0, math.ceil((ends_at - timezone.now()).total_seconds() / 86400))


def set_tenant_trial_days(tenant: Tenant, trial_days: int) -> Tenant:
    days = parse_trial_days(trial_days)
    tenant.trial_ends_at = timezone.now() + timedelta(days=days)
    if tenant.status == Tenant.Status.EXPIRED and days > 0:
        tenant.status = Tenant.Status.TRIAL
        tenant.save(update_fields=["trial_ends_at", "status"])
    else:
        tenant.save(update_fields=["trial_ends_at"])
    return tenant


def add_one_year(day: date) -> date:
    """Same day next year; 29 Feb → 28 Feb (ops-admin.md § Yearly plan)."""
    try:
        return day.replace(year=day.year + 1)
    except ValueError:
        return day.replace(year=day.year + 1, day=28)


def _parse_day(raw, field: str) -> date:
    try:
        return date.fromisoformat(str(raw or "").strip())
    except ValueError:
        raise ValueError(f"{field} must be a date like 2027-10-30") from None


def _start_paid_year(tenant: Tenant, payload: dict) -> list[str]:
    """A shop made active has no trial any more, and its first activation starts the paid
    year. Re-activating (after suspended / expired) keeps the due date it had."""
    from apps.fiscal.numbering import tenant_local_today

    fields: list[str] = []
    if tenant.trial_ends_at is not None:
        payload["trial_ends_at"] = tenant.trial_ends_at.isoformat()
        tenant.trial_ends_at = None
        fields.append("trial_ends_at")
    if tenant.paid_until is None:
        today = tenant_local_today(tenant)
        if tenant.active_since is None:
            tenant.active_since = today
            fields.append("active_since")
        tenant.paid_until = add_one_year(today)
        fields.append("paid_until")
        payload["paid_until"] = tenant.paid_until.isoformat()
    return fields


def _update_paid_year(
    tenant: Tenant,
    *,
    paid_until: str | None,
    renew_year: bool,
    paid_until_was: str | None,
    actor: User | None,
    request_id: str,
) -> None:
    """Set the next payment date by hand, or mark the next year paid (ops-admin.md § Yearly plan)."""
    from apps.audit.services import record_audit
    from apps.fiscal.numbering import tenant_local_today

    if paid_until is not None and renew_year:
        raise ValueError("Send paid_until or renew_year, not both")
    before = tenant.paid_until.isoformat() if tenant.paid_until else None
    if paid_until is not None:
        if tenant.status == Tenant.Status.TRIAL:
            raise ValueError("A trial shop has no paid year. Set Status to active first.")
        day = _parse_day(paid_until, "paid_until")
        if day == tenant.paid_until:
            return
        action = "tenant.subscription.update"
    else:
        if tenant.status != Tenant.Status.ACTIVE:
            raise ValueError("Only an active shop can be marked paid. Set Status to active first.")
        # The date the page showed: a double click or a second tab must not add two years.
        if (paid_until_was or None) != before:
            raise ValueError(
                f"The next payment date is now {before or 'not set'}. "
                "Reload the page and check it before marking paid again."
            )
        day = add_one_year(tenant.paid_until or tenant_local_today(tenant))
        action = "tenant.subscription.renew"
    tenant.paid_until = day
    tenant.save(update_fields=["paid_until"])
    record_audit(
        action=action,
        tenant=tenant,
        actor=actor,
        object_type="Tenant",
        object_id=str(tenant.id),
        request_id=request_id,
        payload={"before": before, "after": day.isoformat()},
    )


def _rewrite_user_usernames_for_slug(tenant: Tenant, *, new_slug: str) -> None:
    """Django USERNAME_FIELD is `{slug}__{login_name}` — keep in sync on rename."""
    for user in User.objects.filter(tenant=tenant).select_for_update():
        user.username = f"{new_slug}__{user.login_name}"
        user.save(update_fields=["username"])


def rename_tenant_slug(tenant: Tenant, new_slug: str) -> Tenant:
    """Change shop code / subdomain and rewrite staff Django usernames + plan code."""
    from django.utils.text import slugify
    from apps.core.tenant_host import is_reserved_slug

    slug = slugify((new_slug or "").strip())
    if not slug:
        raise ValueError("Shop code required")
    if is_reserved_slug(slug):
        raise ValueError(f"Shop code '{slug}' is reserved")
    if slug == tenant.slug:
        return tenant
    if Tenant.objects.filter(slug=slug).exclude(id=tenant.id).exists():
        raise ValueError(f"Shop code '{slug}' already exists")

    old_slug = tenant.slug
    old_plan_code = _plan_code_for_slug(old_slug)
    new_plan_code = _plan_code_for_slug(slug)

    with transaction.atomic():
        _rewrite_user_usernames_for_slug(tenant, new_slug=slug)
        tenant.slug = slug
        tenant.save(update_fields=["slug"])
        plan = tenant.plan
        if (
            plan is not None
            and plan.code == old_plan_code
            and not Plan.objects.filter(code=new_plan_code).exclude(id=plan.id).exists()
        ):
            plan.code = new_plan_code
            plan.name = f"{tenant.name} plan"
            plan.save(update_fields=["code", "name"])
    tenant.refresh_from_db()
    return tenant


def update_ops_tenant(
    tenant: Tenant,
    *,
    name: str | None = None,
    slug: str | None = None,
    status: str | None = None,
    owner_username: str | None = None,
    owner_email: str | None = None,
    trial_days: int | None = None,
    paid_until: str | None = None,
    renew_year: bool = False,
    paid_until_was: str | None = None,
    actor: User | None = None,
    request_id: str = "",
) -> Tenant:
    """Ops PATCH fields for a cafe shop (name, slug/subdomain, status, owner, trial, paid year).

    A status change is audited ``tenant.status.update`` (ops-admin.md); made active, the shop
    loses its trial date and its first activation starts a paid year (§ Yearly plan).
    """
    from apps.audit.services import record_audit

    valid_statuses = {c.value for c in Tenant.Status}

    with transaction.atomic():
        tenant = Tenant.objects.select_for_update().get(id=tenant.id)

        if name is not None:
            cleaned = name.strip()
            if not cleaned:
                raise ValueError("Shop name required")
            tenant.name = cleaned
            tenant.save(update_fields=["name"])
            if tenant.plan_id and tenant.plan.code == _plan_code_for_slug(tenant.slug):
                tenant.plan.name = f"{cleaned} plan"
                tenant.plan.save(update_fields=["name"])

        if slug is not None:
            tenant = rename_tenant_slug(tenant, slug)

        if status is not None:
            next_status = status.strip().lower()
            if next_status not in valid_statuses:
                raise ValueError(
                    f"status must be one of {sorted(valid_statuses)}"
                )
            before = tenant.status
            if next_status != before:
                tenant.status = next_status
                fields = ["status"]
                payload = {"before": before, "after": next_status}
                if next_status == Tenant.Status.ACTIVE:
                    fields += _start_paid_year(tenant, payload)
                tenant.save(update_fields=fields)
                record_audit(
                    action="tenant.status.update",
                    tenant=tenant,
                    actor=actor,
                    object_type="Tenant",
                    object_id=str(tenant.id),
                    request_id=request_id,
                    payload=payload,
                )

        # An active shop has no trial: older web builds re-send trial_days on every Save.
        if trial_days is not None and tenant.status != Tenant.Status.ACTIVE:
            days_before = _whole_days_left(tenant.trial_ends_at)
            ends_before = tenant.trial_ends_at
            set_tenant_trial_days(tenant, trial_days)
            # The superadmin shop page re-sends trial_days on every Save: audit real changes.
            if days_before != int(trial_days):
                record_audit(
                    action="tenant.trial.update",
                    tenant=tenant,
                    actor=actor,
                    object_type="Tenant",
                    object_id=str(tenant.id),
                    request_id=request_id,
                    payload={
                        "before": ends_before.isoformat() if ends_before else None,
                        "after": tenant.trial_ends_at.isoformat(),
                        "trial_days": int(trial_days),
                    },
                )

        if paid_until is not None or renew_year:
            _update_paid_year(
                tenant,
                paid_until=paid_until,
                renew_year=renew_year,
                paid_until_was=paid_until_was,
                actor=actor,
                request_id=request_id,
            )

        owner = (
            User.objects.filter(tenant=tenant, role=User.Role.OWNER)
            .order_by("date_joined")
            .select_for_update()
            .first()
        )
        if owner_username is not None:
            if owner is None:
                raise ValueError("Owner not found")
            login_name = normalize_login_name(owner_username)
            if (
                User.objects.filter(tenant=tenant, login_name=login_name)
                .exclude(id=owner.id)
                .exists()
            ):
                raise ValueError(f"Username '{login_name}' already exists in this shop")
            owner.login_name = login_name
            owner.username = f"{tenant.slug}__{login_name}"
            owner.save(update_fields=["login_name", "username"])

        if owner_email is not None:
            if owner is None:
                raise ValueError("Owner not found")
            # Blank clears email — owner login uses username, email is optional.
            email = (owner_email or "").strip().lower()
            if email and (
                User.objects.filter(tenant=tenant, email=email)
                .exclude(id=owner.id)
                .exists()
            ):
                raise ValueError("Owner email already used in this shop")
            owner.email = email
            owner.save(update_fields=["email"])

    tenant.refresh_from_db()
    return tenant


def provision_trial_tenant(
    *,
    slug: str,
    name: str,
    password: str,
    owner_email: str = "",
    owner_username: str = "",
    # CLI and test fixtures keep the old "small" shop shape (small → restaurant);
    # POST /ops/tenants/ passes its own preset (default basic, plan-modules.md).
    preset: str = PRESET_RESTAURANT,
    features: set[str] | None = None,
    trial_days: int = DEFAULT_TRIAL_DAYS,
    seed_demo: bool = True,
) -> Tenant:
    """Create trial tenant + owner, default branch and tax profiles. ``seed_demo`` adds the
    Kerala cafe demo pack (menu, tables, stock, demo staff) — on for CLI and test fixtures;
    ``POST /ops/tenants/`` passes the superadmin's choice (off unless asked, ops-admin.md)."""
    from apps.core.tenant_host import is_reserved_slug

    if is_reserved_slug(slug):
        raise ValueError(f"Shop code '{slug}' is reserved")

    email = (owner_email or "").strip().lower()
    if owner_username:
        login_name = normalize_login_name(owner_username)
    elif email:
        login_name = login_name_from_email(email)
    else:
        raise ValueError("owner_username required when owner_email is blank")

    days = parse_trial_days(trial_days)
    if features is None:
        try:
            code = normalize_preset(preset)
        except ValueError:
            code = DEFAULT_PRESET
        enabled = features_for_preset(code if code != "custom" else DEFAULT_PRESET)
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
        User.objects.create_user(
            email=email,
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
        if seed_demo:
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


def generate_owner_password(*, seed: str = "") -> str:
    """
    Client-friendly password from shop code / username — not a random soup.

    Pattern: alternating letter case from seed, with 2–3 specials woven in,
    then 4 digits (no lone trailing @####).
    e.g. codesap-cafe → Co@De#Sa$PcAfE4827
    """
    import re
    import secrets

    specials_pool = ("@", "#", "!", "$", "%", "*", "&")
    raw = (seed or "shop").strip().lower()
    letters = "".join(re.findall(r"[a-z0-9]+", raw))
    if not letters:
        letters = "shop"
    # Cap letters that would look odd as digits-only seeds.
    if not any(c.isalpha() for c in letters):
        letters = f"shop{letters}"
    chars: list[str] = []
    letter_i = 0
    for ch in letters:
        if ch.isalpha():
            chars.append(ch.upper() if letter_i % 2 == 0 else ch.lower())
            letter_i += 1
        else:
            chars.append(ch)

    # Weave 2–3 distinct specials at alternating spots (not only at the end).
    symbol_count = 3 if len(chars) >= 6 else 2
    picked = list(secrets.SystemRandom().sample(specials_pool, symbol_count))
    # Spread inserts through the word: after ~1/4, 1/2, 3/4 of letters.
    insert_at: list[int] = []
    for i in range(symbol_count):
        slot = max(1, min(len(chars), round((i + 1) * len(chars) / (symbol_count + 1))))
        insert_at.append(slot)
    # Apply from the end so earlier indexes stay valid.
    for pos, sym in sorted(zip(insert_at, picked), key=lambda x: x[0], reverse=True):
        chars.insert(pos, sym)

    digits = "".join(str(secrets.randbelow(10)) for _ in range(4))
    return f"{''.join(chars)}{digits}"
