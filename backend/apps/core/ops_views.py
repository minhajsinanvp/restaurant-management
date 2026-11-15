"""MeelMate platform ops — create trial shops without Django admin."""
from __future__ import annotations

import math
from datetime import datetime

from django.db import IntegrityError
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.core.authentication import issue_token
from apps.core.handoff import issue_handoff_code
from apps.core.demo_seed import clear_kerala_cafe, seed_kerala_cafe
from apps.core.exceptions import envelope, error_envelope
from apps.core.models import ShopDataClear, Tenant, User
from apps.core.permissions import IsPlatformSuperuser
from apps.core.plan_modules import (
    DEFAULT_PRESET,
    DEFAULT_TRIAL_DAYS,
    PRESET_LABELS,
    areas_payload,
    catalog_payload,
    describe_preset,
    parse_features_payload,
    parse_trial_days,
    presets_payload,
)
from apps.core.serializers import TenantSerializer, UserSerializer
from apps.core.services import (
    PLATFORM_SLUGS,
    CoreConfirmRequired,
    ModuleChangeBlocked,
    change_tenant_features,
    generate_owner_password,
    list_tenant_feature_keys,
    preview_tenant_features,
    provision_trial_tenant,
    tenant_features_payload,
    update_ops_tenant,
)
from apps.core.shop_data_clear import (
    ShopDataClearBlocked,
    clear_overview,
    clear_payload,
    clear_shop_data,
    restore_shop_data,
)
from apps.core.shop_delete import ShopDeleteBlocked, delete_blocker, delete_shop
from apps.core.shop_reset import ShopResetBlocked, reset_preview, reset_shop
from apps.core.tenant_host import is_reserved_slug, tenant_base_domain
from apps.core.throttling import OpsLoginRateThrottle
from apps.fiscal.numbering import tenant_local_today


def _days_left(trial_ends_at: datetime | None) -> int | None:
    """Whole days remaining, rounded up (a fresh 14-day trial shows 14, not 13)."""
    if trial_ends_at is None:
        return None
    seconds = (trial_ends_at - timezone.now()).total_seconds()
    return max(0, math.ceil(seconds / 86400))


def _owner(tenant: Tenant) -> User | None:
    return (
        User.objects.filter(tenant=tenant, role=User.Role.OWNER)
        .order_by("date_joined")
        .first()
    )


def _shop_host(slug: str) -> dict:
    domain = tenant_base_domain()
    subdomain = slug
    return {
        "subdomain": subdomain,
        "domain": domain,
        "url": f"https://{subdomain}.{domain}",
    }


def _login_payload(
    *,
    slug: str,
    username: str,
    email: str,
    password: str,
) -> dict:
    return {
        "shop_code": slug,
        "username": username,
        "email": email,
        "password": password,
        **_shop_host(slug),
    }


_TROUBLE_UNSET = object()


def _shop_payload(tenant: Tenant, trouble=_TROUBLE_UNSET, setup_todo=_TROUBLE_UNSET) -> dict:
    """``trouble``: precomputed ``print_agents_summary.trouble`` (the shop list fetches it
    for every shop at once — ``trouble_by_tenant``); else looked up for this shop."""
    from apps.printjobs.agent_logs import trouble_by_tenant
    from apps.printjobs.services import agents_summary
    from apps.printjobs.tokens import ensure_print_agent_token

    data = TenantSerializer(tenant).data
    owner = _owner(tenant)
    data["owner_email"] = (owner.email or None) if owner else None
    data["owner_username"] = owner.login_name if owner else None
    # Trial days only on a trial shop: an active one showed its leftover "10d trial left".
    on_trial = tenant.status == Tenant.Status.TRIAL
    data["days_left"] = _days_left(tenant.trial_ends_at) if on_trial else None
    # Yearly plan (ops-admin.md § Yearly plan): superadmin only, not in TenantSerializer.
    data["active_since"] = tenant.active_since.isoformat() if tenant.active_since else None
    data["paid_until"] = tenant.paid_until.isoformat() if tenant.paid_until else None
    data["payment_due_in_days"] = (
        (tenant.paid_until - tenant_local_today(tenant)).days if tenant.paid_until else None
    )
    features = list_tenant_feature_keys(tenant)
    data["features"] = features
    describe = describe_preset(features)
    data["preset"] = describe["preset"]  # kept for older web builds
    data["describe"] = describe
    if on_trial and tenant.trial_ends_at:
        data["trial_days"] = _days_left(tenant.trial_ends_at)
    else:
        data["trial_days"] = None
    data["print_agent_token"] = ensure_print_agent_token(tenant)
    from apps.printjobs.printer_health import setup_todo_by_tenant

    if trouble is _TROUBLE_UNSET:
        trouble = trouble_by_tenant([tenant.id]).get(tenant.id)
    if setup_todo is _TROUBLE_UNSET:
        setup_todo = setup_todo_by_tenant([tenant]).get(tenant.id)
    data["print_agents_summary"] = {
        **agents_summary(tenant),
        "trouble": trouble,
        # To-do setup steps across the shop's printers; null = no printer (1.2.7 checklist).
        "setup_todo": setup_todo,
    }
    data["print_agent_confirmed"] = bool(tenant.print_agent_confirmed_at)
    data["print_agent_confirmed_at"] = (
        tenant.print_agent_confirmed_at.isoformat()
        if tenant.print_agent_confirmed_at
        else None
    )
    data["delete_blocked"] = delete_blocker(tenant)
    data.update(_shop_host(tenant.slug))
    return data


def _get_cafe_tenant(tenant_id, rid):
    try:
        tenant = Tenant.objects.select_related("plan").get(id=tenant_id)
    except Tenant.DoesNotExist:
        return None, Response(
            error_envelope(
                code="not_found", message="Shop not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    if tenant.slug in PLATFORM_SLUGS:
        return None, Response(
            error_envelope(
                code="forbidden",
                message="Cannot manage platform tenant this way",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return tenant, None


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([OpsLoginRateThrottle])
def ops_login(request):
    rid = getattr(request, "request_id", None)
    identifier = (
        request.data.get("username")
        or request.data.get("email")
        or ""
    ).strip()
    password = request.data.get("password") or ""
    if not identifier or not password:
        return Response(
            error_envelope(
                code="validation_error",
                message="username (or email) and password required",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    user = None
    ident_lower = identifier.lower()
    candidates = User.objects.filter(is_superuser=True, is_active=True)
    if "@" in identifier:
        candidates = candidates.filter(email=ident_lower)
    else:
        candidates = (
            candidates.filter(login_name__iexact=ident_lower)
            | candidates.filter(username__iexact=identifier)
            | candidates.filter(email__iexact=ident_lower)
        )
    for candidate in candidates:
        if candidate.check_password(password):
            user = candidate
            break
    if user is None:
        return Response(
            error_envelope(
                code="auth_failed",
                message="Invalid credentials",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )

    token = issue_token(user)
    return Response(
        envelope(
            data={"token": token.key, "user": UserSerializer(user).data},
            request_id=rid,
        )
    )


@api_view(["GET", "POST"])
@permission_classes([IsPlatformSuperuser])
def ops_tenants(request):
    rid = getattr(request, "request_id", None)
    if request.method == "GET":
        from apps.printjobs.agent_logs import trouble_by_tenant
        from apps.printjobs.printer_health import setup_todo_by_tenant

        rows = list(
            Tenant.objects.exclude(slug__in=PLATFORM_SLUGS)
            .select_related("plan")
            .order_by("-created_at")
        )
        trouble = trouble_by_tenant([t.id for t in rows])
        setup_todo = setup_todo_by_tenant(rows)
        return Response(
            envelope(
                data=[_shop_payload(t, trouble.get(t.id), setup_todo.get(t.id)) for t in rows],
                request_id=rid,
            )
        )

    name = (request.data.get("name") or "").strip()
    slug = slugify((request.data.get("slug") or "").strip() or name)
    owner_email = (request.data.get("owner_email") or "").strip().lower()
    owner_username = (
        request.data.get("owner_username") or request.data.get("username") or ""
    ).strip()
    password = (request.data.get("password") or "").strip() or generate_owner_password(
        seed=slug or owner_username
    )
    # Kerala demo pack is opt-in (ops-admin.md): real shops start with an empty menu/floor.
    seed_demo = str(request.data.get("seed_demo", "")).strip().lower() in ("1", "true", "yes")
    if not name or not slug or not owner_username:
        return Response(
            error_envelope(
                code="validation_error",
                message="name, slug, and owner_username required (owner_email optional)",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    if is_reserved_slug(slug):
        return Response(
            error_envelope(
                code="validation_error",
                message=f"Shop code '{slug}' is reserved",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    if Tenant.objects.filter(slug=slug).exists():
        return Response(
            error_envelope(
                code="conflict",
                message=f"Shop code '{slug}' already exists",
                request_id=rid,
            ),
            status=status.HTTP_409_CONFLICT,
        )
    try:
        preset, features = parse_features_payload(request.data)
        trial_days = parse_trial_days(request.data.get("trial_days"))
        tenant = provision_trial_tenant(
            slug=slug,
            name=name,
            owner_email=owner_email,
            owner_username=owner_username,
            password=password,
            preset=preset,
            features=features,
            trial_days=trial_days,
            seed_demo=False,
        )
        seed = seed_kerala_cafe(tenant) if seed_demo else None
    except IntegrityError:
        return Response(
            error_envelope(
                code="conflict",
                message="Could not create shop (duplicate)",
                request_id=rid,
            ),
            status=status.HTTP_409_CONFLICT,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="validation_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    owner = _owner(tenant)
    return Response(
        envelope(
            data={
                "tenant": _shop_payload(tenant),
                "owner": {
                    "username": owner.login_name if owner else owner_username,
                    "email": owner_email,
                    "role": User.Role.OWNER,
                },
                "login": _login_payload(
                    slug=tenant.slug,
                    username=owner.login_name if owner else owner_username,
                    email=owner_email,
                    password=password,
                ),
                "seed": seed,
            },
            request_id=rid,
        ),
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET"])
@permission_classes([IsPlatformSuperuser])
def ops_modules(request):
    rid = getattr(request, "request_id", None)
    return Response(
        envelope(
            data={
                "catalog": catalog_payload(),
                "areas": areas_payload(),
                "presets": presets_payload(),
                "preset_labels": dict(PRESET_LABELS),
                "default_preset": DEFAULT_PRESET,
                "default_trial_days": DEFAULT_TRIAL_DAYS,
            },
            request_id=rid,
        )
    )


@api_view(["PATCH", "DELETE"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_detail(request, tenant_id):
    """
    PATCH: update editable shop fields. Body (any subset):
      name, slug|subdomain|shop_code, status, owner_username, owner_email, trial_days,
      paid_until | renew_year + paid_until_was (ops-admin.md § Yearly plan)

    DELETE ``{ confirm_slug }``: delete a suspended shop that never issued a bill
    (ops-admin.md § Delete a shop).
    """
    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    data = request.data or {}
    if request.method == "DELETE":
        try:
            result = delete_shop(
                tenant,
                confirm_slug=str(data.get("confirm_slug") or ""),
                actor=request.user,
                request_id=rid or "",
            )
        except ShopDeleteBlocked as exc:
            return Response(
                error_envelope(code=exc.code, message=str(exc), request_id=rid),
                status=status.HTTP_409_CONFLICT,
            )
        except ValueError as exc:
            return Response(
                error_envelope(code="validation_error", message=str(exc), request_id=rid),
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(envelope(data=result, request_id=rid))
    slug = data.get("slug")
    if slug is None:
        slug = data.get("subdomain")
    if slug is None:
        slug = data.get("shop_code")
    kwargs: dict = {}
    if "name" in data:
        kwargs["name"] = data.get("name")
    if slug is not None:
        kwargs["slug"] = slug
    if "status" in data:
        kwargs["status"] = data.get("status")
    if "owner_username" in data or "username" in data:
        kwargs["owner_username"] = data.get("owner_username") or data.get("username")
    if "owner_email" in data:
        kwargs["owner_email"] = data.get("owner_email")
    if "trial_days" in data:
        kwargs["trial_days"] = data.get("trial_days")
    if "paid_until" in data:
        kwargs["paid_until"] = data.get("paid_until") or ""
    if _truthy(data.get("renew_year")):
        kwargs["renew_year"] = True
        kwargs["paid_until_was"] = data.get("paid_until_was") or None
    if not kwargs:
        return Response(
            error_envelope(
                code="validation_error",
                message=(
                    "Provide name, slug/subdomain/shop_code, status, "
                    "owner_username, owner_email, trial_days, paid_until and/or renew_year"
                ),
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        tenant = update_ops_tenant(
            tenant, actor=request.user, request_id=rid or "", **kwargs
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="validation_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    except IntegrityError:
        return Response(
            error_envelope(
                code="conflict",
                message="Could not update shop (duplicate)",
                request_id=rid,
            ),
            status=status.HTTP_409_CONFLICT,
        )
    return Response(envelope(data=_shop_payload(tenant), request_id=rid))


@api_view(["GET"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_print_agents(request, tenant_id):
    """Superadmin: the shop's print apps (print-jobs.md § Ops). Routing: § Printer map."""
    from apps.printjobs.agent_logs import ops_agent_rows
    from apps.printjobs.models import PrintAgent

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    qs = (
        PrintAgent.objects.for_tenant(tenant)
        .prefetch_related("stations")
        .order_by("-last_seen", "agent_id")
    )
    # += log_requested_at, last_log, failed_30m (print-jobs.md § Print app log).
    return Response(envelope(data=ops_agent_rows(tenant, qs), request_id=rid))


@api_view(["GET", "PATCH"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_print_copies(request, tenant_id):
    """Superadmin: copies per print kind for a shop (print-jobs.md § Copies).

    PATCH ``{ bill?, kot?, credit_note?, z_report? }`` (1–3 each). Audited ``print.copies.update``.
    """
    from apps.audit.services import record_audit
    from apps.printjobs.services import PrintConfigError, print_copies, set_print_copies

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    if request.method == "PATCH":
        try:
            before, after = set_print_copies(tenant, dict(request.data or {}))
        except PrintConfigError as exc:
            return Response(
                error_envelope(code="validation_error", message=str(exc), request_id=rid),
                status=status.HTTP_400_BAD_REQUEST,
            )
        changed = [k for k in after if before.get(k) != after.get(k)]
        if changed:
            record_audit(
                action="print.copies.update",
                tenant=tenant,
                actor=request.user,
                object_type="tenant",
                object_id=str(tenant.id),
                request_id=rid or "",
                payload={
                    "before": {k: before[k] for k in changed},
                    "after": {k: after[k] for k in changed},
                    "changed": changed,
                },
            )
    return Response(envelope(data=print_copies(tenant), request_id=rid))


@api_view(["GET", "PATCH"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_bill_printing(request, tenant_id):
    """Superadmin: what prints when a shop's bill is paid (quick-bill.md § Printing when a bill
    is paid), superadmin only since 2026-10-29.

    PATCH ``{ paid_bill_print }`` = one of ``Tenant.PaidBillPrint`` exactly, else 400. Audited
    ``tenant.settings.update`` on the shop when the value changes."""
    from apps.audit.services import record_audit

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    if request.method == "PATCH":
        body = request.data if isinstance(request.data, dict) else {}
        value = body.get("paid_bill_print")
        choices = Tenant.PaidBillPrint.values
        if not isinstance(value, str) or value not in choices:
            message = f"paid_bill_print must be one of: {', '.join(choices)}"
            return Response(
                error_envelope(
                    code="validation_error",
                    message=message,
                    details={"paid_bill_print": message},
                    request_id=rid,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
        before = tenant.paid_bill_print
        if value != before:
            tenant.paid_bill_print = value
            tenant.save(update_fields=["paid_bill_print"])
            record_audit(
                action="tenant.settings.update",
                tenant=tenant,
                actor=request.user,
                object_type="tenant",
                object_id=str(tenant.id),
                request_id=rid or "",
                payload={
                    "before": {"paid_bill_print": before},
                    "after": {"paid_bill_print": value},
                    "changed": ["paid_bill_print"],
                },
            )
    return Response(
        envelope(data={"paid_bill_print": tenant.paid_bill_print}, request_id=rid)
    )


@api_view(["GET", "PATCH"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_manager_pin(request, tenant_id):
    """Superadmin: the shop's one Manager PIN switch (manager-approval.md § Shop setting),
    superadmin only since 2026-10-30.

    PATCH ``{ manager_pin_required }`` = a JSON boolean, else 400. Audited
    ``tenant.settings.update`` on the shop when the value changes. ``managers_with_pin``: active
    owners/managers with a PIN set (0 with the switch on = nobody can approve a cashier)."""
    from apps.audit.services import record_audit
    from apps.core.approvals import count_managers_with_pin

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    if request.method == "PATCH":
        body = request.data if isinstance(request.data, dict) else {}
        value = body.get("manager_pin_required")
        if not isinstance(value, bool):
            message = "manager_pin_required must be true or false"
            return Response(
                error_envelope(
                    code="validation_error",
                    message=message,
                    details={"manager_pin_required": message},
                    request_id=rid,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
        before = bool(tenant.manager_pin_required)
        if value != before:
            tenant.manager_pin_required = value
            tenant.save(update_fields=["manager_pin_required"])
            record_audit(
                action="tenant.settings.update",
                tenant=tenant,
                actor=request.user,
                object_type="tenant",
                object_id=str(tenant.id),
                request_id=rid or "",
                payload={
                    "before": {"manager_pin_required": before},
                    "after": {"manager_pin_required": value},
                    "changed": ["manager_pin_required"],
                },
            )
    return Response(
        envelope(
            data={
                "manager_pin_required": bool(tenant.manager_pin_required),
                "managers_with_pin": count_managers_with_pin(tenant),
            },
            request_id=rid,
        )
    )


def _print_config_error(exc, rid):
    """``PrintConfigError`` → 400 ``validation_error`` (``details`` names the field)."""
    return Response(
        error_envelope(
            code="validation_error",
            message=str(exc),
            details=getattr(exc, "details", None),
            request_id=rid,
        ),
        status=status.HTTP_400_BAD_REQUEST,
    )


@api_view(["GET", "PUT"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_printer_map(request, tenant_id):
    """Superadmin: printer → what it prints (print-jobs.md § Printer map).

    PUT is the whole map ``{ printers: [{ id, branch_id?, bills, kot, cash_drawer,
    drawer_pin?, section_ids?, paper_mm? }], print_job_timeout_seconds? }``; audited
    ``print.map.update``.
    """
    from apps.printjobs.printer_map import printer_map, save_printer_map
    from apps.printjobs.services import PrintConfigError

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    if request.method == "PUT":
        try:
            data = save_printer_map(tenant, request.data, actor=request.user, request_id=rid or "")
        except PrintConfigError as exc:
            return _print_config_error(exc, rid)
        return Response(envelope(data=data, request_id=rid))
    return Response(envelope(data=printer_map(tenant), request_id=rid))


@api_view(["POST"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_kot_sections(request, tenant_id):
    """Superadmin: add a KOT section ``{ name, branch_id?, category_ids? }`` (§ Printer map)."""
    from apps.printjobs.printer_map import create_kot_section
    from apps.printjobs.services import PrintConfigError

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    try:
        data = create_kot_section(tenant, request.data, actor=request.user, request_id=rid or "")
    except PrintConfigError as exc:
        return _print_config_error(exc, rid)
    return Response(envelope(data=data, request_id=rid), status=status.HTTP_201_CREATED)


@api_view(["PATCH", "DELETE"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_kot_section_detail(request, tenant_id, section_id):
    """Superadmin: rename a KOT section / replace its categories, or delete it."""
    from apps.printjobs.printer_map import delete_kot_section, get_section, update_kot_section
    from apps.printjobs.services import PrintConfigError

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    section = get_section(tenant, section_id)  # tenant-scoped; Bills / Kitchen → 404
    if section is None:
        return Response(
            error_envelope(code="not_found", message="KOT section not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    try:
        if request.method == "DELETE":
            delete_kot_section(tenant, section, actor=request.user, request_id=rid or "")
            return Response(
                envelope(data={"id": str(section_id), "deleted": True}, request_id=rid)
            )
        data = update_kot_section(
            tenant, section, request.data, actor=request.user, request_id=rid or ""
        )
    except PrintConfigError as exc:
        return _print_config_error(exc, rid)
    return Response(envelope(data=data, request_id=rid))


@api_view(["DELETE"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_print_agent_detail(request, tenant_id, agent_pk):
    """Superadmin: forget an old print app (same rules as the old shop delete: 409
    ``agent_online`` while it runs). Audited ``print.agent.delete``."""
    from apps.audit.services import record_audit
    from apps.printjobs.models import PrintAgent
    from apps.printjobs.services import PrintAgentOnline, delete_agent

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    agent = PrintAgent.objects.for_tenant(tenant).filter(pk=agent_pk).first()
    if agent is None:
        return Response(
            error_envelope(code="not_found", message="Print agent not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    snapshot = {
        "agent_id": agent.agent_id,
        "device_label": agent.device_label,
        "agent_version": agent.agent_version,
        "last_seen": agent.last_seen.isoformat() if agent.last_seen else None,
    }
    try:
        delete_agent(tenant=tenant, agent=agent)
    except PrintAgentOnline:
        return Response(
            error_envelope(
                code="agent_online",
                message="This print app is running. Quit it on that computer first, then remove it.",
                request_id=rid,
            ),
            status=status.HTTP_409_CONFLICT,
        )
    record_audit(
        action="print.agent.delete",
        tenant=tenant,
        actor=request.user,
        object_type="PrintAgent",
        object_id=str(agent_pk),
        request_id=rid or "",
        payload=snapshot,
    )
    return Response(envelope(data={"id": str(agent_pk), "deleted": True}, request_id=rid))


def _ops_agent_or_404(tenant, agent_pk, rid):
    from apps.printjobs.models import PrintAgent

    agent = PrintAgent.objects.for_tenant(tenant).filter(pk=agent_pk).first()
    if agent is None:
        return None, Response(
            error_envelope(code="not_found", message="Print agent not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    return agent, None


@api_view(["POST"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_print_agent_log_request(request, tenant_id, agent_pk):
    """Superadmin: ask the print app for its log (print-jobs.md § Print app log). Sets
    ``log_requested_at``; the app sees ``send_log: true`` on its next heartbeat. Audited
    ``print.agent.log_request``. Returns the ops agent row."""
    from apps.audit.services import record_audit
    from apps.printjobs.agent_logs import ops_agent_rows, request_agent_log
    from apps.printjobs.models import PrintAgent

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    agent, err = _ops_agent_or_404(tenant, agent_pk, rid)
    if err:
        return err
    request_agent_log(tenant=tenant, agent=agent)
    record_audit(
        action="print.agent.log_request",
        tenant=tenant,
        actor=request.user,
        object_type="PrintAgent",
        object_id=str(agent.pk),
        request_id=rid or "",
        payload={"agent_id": agent.agent_id},
    )
    agent = PrintAgent.objects.for_tenant(tenant).prefetch_related("stations").get(pk=agent.pk)
    return Response(envelope(data=ops_agent_rows(tenant, [agent])[0], request_id=rid))


@api_view(["GET"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_print_agent_logs(request, tenant_id, agent_pk):
    """Superadmin: the print app's uploaded logs, newest first, without the text."""
    from apps.printjobs.agent_logs import agent_log_rows

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    agent, err = _ops_agent_or_404(tenant, agent_pk, rid)
    if err:
        return err
    return Response(envelope(data=agent_log_rows(tenant=tenant, agent=agent), request_id=rid))


@api_view(["GET"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_print_agent_log_detail(request, tenant_id, agent_pk, log_id):
    """Superadmin: one uploaded log with its text. Audited ``print.agent.log_read``."""
    from apps.audit.services import record_audit
    from apps.printjobs.agent_logs import log_row
    from apps.printjobs.models import PrintAgentLog

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    agent, err = _ops_agent_or_404(tenant, agent_pk, rid)
    if err:
        return err
    log = PrintAgentLog.objects.for_tenant(tenant).filter(agent=agent, pk=log_id).first()
    if log is None:
        return Response(
            error_envelope(code="not_found", message="Log not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    record_audit(
        action="print.agent.log_read",
        tenant=tenant,
        actor=request.user,
        object_type="PrintAgentLog",
        object_id=str(log.pk),
        request_id=rid or "",
        payload={"agent_id": agent.agent_id, "log_id": str(log.pk)},
    )
    return Response(envelope(data={**log_row(log), "text": log.text}, request_id=rid))


@api_view(["POST"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_print_agent_new_roll(request, tenant_id, agent_pk):
    """Superadmin "New roll fitted" (print-jobs.md § Paper low): counter reset, audited
    ``print.agent.new_roll { source: superadmin }``; returns the ops agent row."""
    from apps.printjobs.agent_logs import ops_agent_rows
    from apps.printjobs.models import PrintAgent
    from apps.printjobs.printer_health import new_roll

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    agent, err = _ops_agent_or_404(tenant, agent_pk, rid)
    if err:
        return err
    new_roll(tenant=tenant, agent=agent, source="superadmin", actor=request.user, request_id=rid or "")
    agent = PrintAgent.objects.for_tenant(tenant).prefetch_related("stations").get(pk=agent.pk)
    return Response(envelope(data=ops_agent_rows(tenant, [agent])[0], request_id=rid))


@api_view(["GET"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_paper_use(request, tenant_id):
    """Superadmin paper use per printer per day (print-jobs.md § 5), ``?days=1..31``."""
    from apps.printjobs.printer_health import clean_days, paper_use

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    try:
        days = clean_days(request.query_params.get("days"))
    except ValueError as exc:
        return Response(
            error_envelope(
                code="validation_error", message=str(exc), details={"days": [str(exc)]},
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(envelope(data=paper_use(tenant, days=days), request_id=rid))


@api_view(["GET", "POST", "PATCH", "DELETE"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_bill_logo(request, tenant_id):
    """Shop logo on print-app bills (print-jobs.md § 7). GET → ``{bill_logo_url,
    bill_logo_enabled, width_px}``; POST multipart ``image`` (PNG / JPEG ≤ 300 KB) uploads or
    replaces it (field ``logo``); PATCH ``{bill_logo_enabled}``; DELETE removes the logo (and turns it off).
    Changes audited ``print.bill_logo.update``."""
    import uuid as _uuid

    from apps.audit.services import record_audit
    from apps.catalog.uploads import ImageRejected, validate_catalog_image
    from apps.printjobs.printer_health import BILL_LOGO_MAX_BYTES, bill_logo_settings

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err

    def invalid(field, message):
        return Response(
            error_envelope(
                code="validation_error", message=message, details={field: [message]},
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    def audit(change: dict):
        record_audit(
            action="print.bill_logo.update",
            tenant=tenant,
            actor=request.user,
            object_type="tenant",
            object_id=str(tenant.id),
            request_id=rid or "",
            payload=change,
        )

    if request.method == "POST":
        # File field ``logo`` (web helper); ``image`` accepted too (catalog uploads' name).
        upload = request.FILES.get("logo") or request.FILES.get("image")
        if upload is not None and upload.size > BILL_LOGO_MAX_BYTES:
            return invalid("logo", "Logo must be 300 KB or smaller.")
        try:
            ext = validate_catalog_image(upload)
        except ImageRejected as exc:
            return invalid("logo", str(exc).replace("(field 'image')", "(field 'logo')"))
        if ext not in ("png", "jpg"):
            return invalid("logo", "Logo must be a PNG or JPEG file.")
        old = tenant.bill_logo.name if tenant.bill_logo else ""
        tenant.bill_logo.save(f"{tenant.id}/{_uuid.uuid4().hex[:12]}.{ext}", upload, save=False)
        tenant.save(update_fields=["bill_logo", "bill_logo_width_px"])
        if old:
            tenant.bill_logo.storage.delete(old)
        audit({"logo": "uploaded", "width_px": tenant.bill_logo_width_px})
    elif request.method == "PATCH":
        body = request.data if isinstance(request.data, dict) else {}
        value = body.get("bill_logo_enabled")
        if not isinstance(value, bool):
            return invalid("bill_logo_enabled", "bill_logo_enabled must be true or false")
        if value and not tenant.bill_logo:
            return invalid("bill_logo_enabled", "Upload a logo first.")
        if tenant.bill_logo_enabled != value:
            tenant.bill_logo_enabled = value
            tenant.save(update_fields=["bill_logo_enabled"])
            audit({"bill_logo_enabled": value})
    elif request.method == "DELETE":
        if tenant.bill_logo:
            tenant.bill_logo.delete(save=False)
            tenant.bill_logo = None
            tenant.bill_logo_width_px = None
            tenant.bill_logo_enabled = False
            tenant.save(update_fields=["bill_logo", "bill_logo_width_px", "bill_logo_enabled"])
            audit({"logo": "removed"})
    return Response(envelope(data=bill_logo_settings(tenant, request), request_id=rid))


def _truthy(raw) -> bool:
    if isinstance(raw, bool):
        return raw
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


def _requested_features(tenant: Tenant, body: dict) -> set[str]:
    """PATCH / preview body → the full feature set asked for (``ValueError`` if bad)."""
    if "features" not in body and "enabled" not in body and not body.get("preset"):
        raise ValueError("features, enabled, or preset required")
    _preset, features = parse_features_payload(
        body,
        default_preset=body.get("preset") or DEFAULT_PRESET,
        base_features=list_tenant_feature_keys(tenant),
    )
    return features


@api_view(["GET", "PUT", "PATCH"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_features(request, tenant_id):
    """GET the shop's switches; PATCH ``features[] | enabled{} | preset`` (+
    ``confirm_core_off``). 409 ``module_blocked`` / 400 ``core_confirm_required``
    (plan-modules.md § Ops API)."""
    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    if request.method == "GET":
        return Response(
            envelope(data=tenant_features_payload(tenant), request_id=rid)
        )
    body = dict(request.data or {})
    try:
        features = _requested_features(tenant, body)
        payload = change_tenant_features(
            tenant,
            features,
            confirm_core_off=_truthy(body.get("confirm_core_off")),
            actor=request.user,
            request_id=rid or "",
        )
        tenant.refresh_from_db()
    except ModuleChangeBlocked as exc:
        return Response(
            error_envelope(
                code="module_blocked",
                message=str(exc),
                details={"blockers": exc.blockers},
                request_id=rid,
            ),
            status=status.HTTP_409_CONFLICT,
        )
    except CoreConfirmRequired as exc:
        return Response(
            error_envelope(
                code="core_confirm_required",
                message=str(exc),
                details={"core_off": exc.core_off},
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="validation_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(
        envelope(
            data={**payload, "tenant": _shop_payload(tenant)},
            request_id=rid,
        )
    )


@api_view(["POST"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_features_preview(request, tenant_id):
    """What a features PATCH with this body would do; nothing is saved
    (plan-modules.md § Ops API)."""
    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    try:
        features = _requested_features(tenant, dict(request.data or {}))
    except ValueError as exc:
        return Response(
            error_envelope(code="validation_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(
        envelope(data=preview_tenant_features(tenant, features), request_id=rid)
    )


# Ops shop preview — surface → preferred staff roles (first match wins).
_PREVIEW_SURFACES: dict[str, dict] = {
    "admin": {
        "path": "/admin/login",
        "roles": (User.Role.OWNER, User.Role.MANAGER),
    },
    "pos": {
        "path": "/pos/login",
        "roles": (
            User.Role.CASHIER,
            User.Role.WAITER,
            User.Role.OWNER,
            User.Role.MANAGER,
        ),
    },
    "kds": {
        "path": "/kds/login",
        "roles": (User.Role.KITCHEN, User.Role.OWNER, User.Role.MANAGER),
    },
}


@api_view(["POST"])
@permission_classes([IsPlatformSuperuser])
def ops_shop_preview(request, tenant_id):
    """
    Issue a real shop-user token so ops can open admin / POS / KDS as that cafe.

    Body: { surface: "admin"|"pos"|"kds", role?: UserRole }
    """
    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err

    data = request.data if isinstance(request.data, dict) else {}
    surface = (data.get("surface") or "admin").strip().lower()
    if surface not in _PREVIEW_SURFACES:
        return Response(
            error_envelope(
                code="validation_error",
                message="surface must be admin, pos, or kds",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    role_raw = (data.get("role") or "").strip().lower()
    valid_roles = {c.value for c in User.Role}
    if role_raw and role_raw not in valid_roles:
        return Response(
            error_envelope(
                code="validation_error",
                message=f"role must be one of {sorted(valid_roles)}",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    qs = User.objects.filter(tenant=tenant, is_active=True, can_sign_in=True)
    user = None
    if role_raw:
        user = qs.filter(role=role_raw).order_by("date_joined").first()
    else:
        for role in _PREVIEW_SURFACES[surface]["roles"]:
            user = qs.filter(role=role).order_by("date_joined").first()
            if user is not None:
                break

    if user is None:
        return Response(
            error_envelope(
                code="not_found",
                message=(
                    "No matching shop user for this preview. "
                    "Load Kerala demo or create staff first."
                ),
                request_id=rid,
            ),
            status=status.HTTP_404_NOT_FOUND,
        )

    token = issue_token(user)
    cfg = _PREVIEW_SURFACES[surface]
    try:
        # Cross-subdomain previews open `<cafe>/<surface>/login#mmcode=` (auth.md handoff).
        handoff_code = issue_handoff_code(
            user=user, surface=surface, binding=data.get("handoff_binding")
        )
    except (PermissionError, ValueError):
        handoff_code = None
    return Response(
        envelope(
            data={
                "surface": surface,
                "path": cfg["path"],
                "slug": tenant.slug,
                "token": token.key,
                "handoff_code": handoff_code,
                "user": UserSerializer(user).data,
                "as_role": user.role,
                "as_username": user.login_name,
                **_shop_host(tenant.slug),
            },
            request_id=rid,
        )
    )


@api_view(["POST"])
@permission_classes([IsPlatformSuperuser])
def ops_owner_password(request, tenant_id):
    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    owner = (
        User.objects.filter(tenant=tenant, role=User.Role.OWNER)
        .order_by("date_joined")
        .first()
    )
    password = (request.data.get("password") or "").strip() or generate_owner_password(
        seed=tenant.slug or (owner.login_name if owner else "")
    )
    if owner is None:
        return Response(
            error_envelope(
                code="not_found", message="Owner not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    owner.set_password(password)
    owner.save(update_fields=["password"])
    Token.objects.filter(user=owner).delete()
    return Response(
        envelope(
            data={
                "login": _login_payload(
                    slug=tenant.slug,
                    username=owner.login_name,
                    email=owner.email,
                    password=password,
                )
            },
            request_id=rid,
        )
    )


@api_view(["POST"])
@permission_classes([IsPlatformSuperuser])
def ops_print_agent_token(request, tenant_id):
    """
    Manage shop print-agent token.

    Body:
      action?: "create"|"rotate"|"confirm"|"republish"  (default create/ensure)
      rotate?: bool  (legacy — same as action=rotate)
    """
    from apps.printjobs.tokens import (
        PrintAgentTokenLocked,
        confirm_print_agent_token,
        ensure_print_agent_token,
        republish_print_agent_token,
        rotate_print_agent_token,
    )

    rid = getattr(request, "request_id", None)
    try:
        tenant = Tenant.objects.get(id=tenant_id)
    except Tenant.DoesNotExist:
        return Response(
            error_envelope(
                code="not_found", message="Shop not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    if tenant.slug in PLATFORM_SLUGS:
        return Response(
            error_envelope(
                code="forbidden",
                message="Cannot manage platform tenant this way",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    data = request.data or {}
    action = (data.get("action") or "").strip().lower()
    if not action and data.get("rotate"):
        action = "rotate"
    if not action:
        action = "create"

    try:
        if action == "confirm":
            if not tenant.print_agent_token:
                return Response(
                    error_envelope(
                        code="validation_error",
                        message="Create a token and build the cafe app before confirming",
                        request_id=rid,
                    ),
                    status=status.HTTP_400_BAD_REQUEST,
                )
            token = confirm_print_agent_token(tenant)
        elif action == "republish":
            republish_print_agent_token(tenant)
            token = ensure_print_agent_token(tenant)
        elif action == "rotate":
            token = rotate_print_agent_token(tenant)
        else:
            token = ensure_print_agent_token(tenant)
    except PrintAgentTokenLocked as exc:
        return Response(
            error_envelope(
                code="token_locked",
                message=str(exc),
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    tenant.refresh_from_db()
    return Response(
        envelope(
            data={
                "tenant": _shop_payload(tenant),
                "print_agent_token": token,
                "print_agent_confirmed": bool(tenant.print_agent_confirmed_at),
            },
            request_id=rid,
        )
    )


@api_view(["POST"])
@permission_classes([IsPlatformSuperuser])
def ops_seed_shop(request, tenant_id):
    rid = getattr(request, "request_id", None)
    try:
        tenant = Tenant.objects.get(id=tenant_id)
    except Tenant.DoesNotExist:
        return Response(
            error_envelope(
                code="not_found", message="Shop not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    if tenant.slug in PLATFORM_SLUGS:
        return Response(
            error_envelope(
                code="forbidden",
                message="Cannot seed platform tenant",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    seed = seed_kerala_cafe(tenant)
    return Response(
        envelope(
            data={"tenant": _shop_payload(tenant), "seed": seed},
            request_id=rid,
        )
    )


@api_view(["POST"])
@permission_classes([IsPlatformSuperuser])
def ops_clear_demo(request, tenant_id):
    rid = getattr(request, "request_id", None)
    try:
        tenant = Tenant.objects.get(id=tenant_id)
    except Tenant.DoesNotExist:
        return Response(
            error_envelope(
                code="not_found", message="Shop not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    if tenant.slug in PLATFORM_SLUGS:
        return Response(
            error_envelope(
                code="forbidden",
                message="Cannot clear platform tenant",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    cleared = clear_kerala_cafe(tenant)
    return Response(
        envelope(
            data={"tenant": _shop_payload(tenant), "cleared": cleared},
            request_id=rid,
        )
    )


@api_view(["GET", "POST"])
@permission_classes([IsPlatformSuperuser])
def ops_clear_data(request, tenant_id):
    """GET: modules with what a clear would hide + recent clears. POST ``{ modules,
    confirm_slug }``: soft-clear them (ops-admin.md § Clear shop data)."""
    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    if request.method == "GET":
        return Response(envelope(data=clear_overview(tenant), request_id=rid))
    data = request.data or {}
    try:
        record = clear_shop_data(
            tenant,
            modules=data.get("modules"),
            confirm_slug=str(data.get("confirm_slug") or ""),
            actor=request.user,
            request_id=rid or "",
        )
    except ShopDataClearBlocked as exc:
        return Response(
            error_envelope(code=exc.code, message=str(exc), request_id=rid),
            status=status.HTTP_409_CONFLICT,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="validation_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(
        envelope(data={"clear": clear_payload(record)}, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["POST"])
@permission_classes([IsPlatformSuperuser])
def ops_clear_data_restore(request, tenant_id, clear_id):
    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    try:
        record = restore_shop_data(tenant, clear_id, actor=request.user, request_id=rid or "")
    except ShopDataClear.DoesNotExist:
        return Response(
            error_envelope(code="not_found", message="Clear not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    except ShopDataClearBlocked as exc:
        return Response(
            error_envelope(code=exc.code, message=str(exc), request_id=rid),
            status=status.HTTP_409_CONFLICT,
        )
    return Response(envelope(data={"clear": clear_payload(record)}, request_id=rid))


@api_view(["GET", "POST"])
@permission_classes([IsPlatformSuperuser])
def ops_shop_reset(request, tenant_id):
    """GET: what a reset would delete now. POST ``{ confirm_slug, remove_staff? }``: delete a
    trial shop's test activity, keep its setup (ops-admin.md § Reset a shop for go-live)."""
    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    if request.method == "GET":
        return Response(envelope(data=reset_preview(tenant), request_id=rid))
    data = request.data or {}
    try:
        result = reset_shop(
            tenant,
            confirm_slug=str(data.get("confirm_slug") or ""),
            remove_staff=data.get("remove_staff") is True,
            actor=request.user,
            request_id=rid or "",
        )
    except ShopResetBlocked as exc:
        return Response(
            error_envelope(code=exc.code, message=str(exc), request_id=rid),
            status=status.HTTP_409_CONFLICT,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="validation_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(envelope(data={"reset": result}, request_id=rid))


@api_view(["GET", "POST"])
@permission_classes([IsPlatformSuperuser])
def ops_demo(request, tenant_id):
    """GET: the shop's loaded demo, or why it can't load. POST: Load demo — the Kerala setup
    for every module, then (trial shop, not loaded yet) 90 days of activity
    (ops-admin.md § Full demo)."""
    from apps.core.demo_activity import (
        BLOCK_MESSAGES as DEMO_BLOCKS,
        demo_blocker,
        demo_payload,
        demo_status,
        load_demo_activity,
    )

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    if request.method == "GET":
        return Response(envelope(data=demo_status(tenant), request_id=rid))
    seed = seed_kerala_cafe(tenant, all_modules=True)
    skipped = demo_blocker(tenant)
    demo = None
    if skipped is None:
        try:
            demo = demo_payload(
                load_demo_activity(tenant, actor=request.user, request_id=rid or "")
            )
        except ValueError as exc:
            skipped = str(exc)
    tenant.refresh_from_db()
    return Response(
        envelope(
            data={
                "tenant": _shop_payload(tenant),
                "seed": seed,
                "demo": demo,
                "skipped": skipped,
                "skipped_message": DEMO_BLOCKS.get(skipped, skipped) if skipped else "",
            },
            request_id=rid,
        )
    )


@api_view(["POST"])
@permission_classes([IsPlatformSuperuser])
def ops_demo_clear(request, tenant_id):
    """Clear demo: delete the demo activity (bills, orders, cash days … made by Load demo,
    never the shop's own), then hide the Kerala setup (ops-admin.md § Full demo)."""
    from apps.core.demo_activity import clear_demo_activity

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    activity = clear_demo_activity(tenant, actor=request.user, request_id=rid or "")
    cleared = clear_kerala_cafe(tenant)
    tenant.refresh_from_db()
    return Response(
        envelope(
            data={"tenant": _shop_payload(tenant), "activity": activity, "cleared": cleared},
            request_id=rid,
        )
    )
