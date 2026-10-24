"""Superadmin: permanently delete a shop that never issued a bill (ops-admin.md § Delete a shop).

A shop that closed a bill or wrote a credit note must keep its GST records, so it can
only be suspended. The shop must be suspended first (nobody can bill while it is being
deleted), and a shop that holds a platform staff login is never deleted.

Rows go model by model in an order computed from the model graph: anything that
``PROTECT``s a model (or something that model cascades into) is deleted before it, so
new tenant models need no change here.
"""
from __future__ import annotations

import shutil
from collections import Counter
from functools import cache
from graphlib import TopologicalSorter
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.db import models, transaction

from apps.core.models import Tenant, User
from apps.core.services import _plan_code_for_slug

BLOCK_PLATFORM_STAFF = "shop_has_platform_staff"
BLOCK_HAS_BILLS = "shop_has_bills"
BLOCK_NOT_SUSPENDED = "shop_not_suspended"

BLOCK_MESSAGES = {
    BLOCK_PLATFORM_STAFF: "A MeelMate staff login belongs to this shop, so it can't be deleted.",
    BLOCK_HAS_BILLS: (
        "This shop has closed bills or credit notes. They must be kept for GST, "
        "so the shop can only be suspended."
    ),
    BLOCK_NOT_SUSPENDED: "Suspend the shop first, then delete it.",
}


class ShopDeleteBlocked(Exception):
    def __init__(self, code: str):
        super().__init__(BLOCK_MESSAGES[code])
        self.code = code


def delete_blocker(tenant: Tenant) -> str | None:
    """Why this shop can't be deleted right now, or None."""
    from apps.billing.models import Invoice
    from apps.fiscal.models import CreditNote, DocumentSequence

    if User.objects.filter(tenant=tenant, is_superuser=True).exists():
        return BLOCK_PLATFORM_STAFF
    issued = (
        Invoice.objects.for_tenant(tenant)
        .filter(models.Q(status=Invoice.Status.CLOSED) | models.Q(closed_at__isnull=False))
        .exists()
        or CreditNote.objects.for_tenant(tenant).exists()
        or DocumentSequence.objects.for_tenant(tenant).filter(next_value__gt=1).exists()
    )
    if issued:
        return BLOCK_HAS_BILLS
    if tenant.status != Tenant.Status.SUSPENDED:
        return BLOCK_NOT_SUSPENDED
    return None


def _tenant_fk(model: type[models.Model]) -> str | None:
    """Name of the model's CASCADE foreign key to Tenant, if it has one."""
    for field in model._meta.concrete_fields:
        if (
            isinstance(field, models.ForeignKey)
            and field.related_model is Tenant
            and field.remote_field.on_delete is models.CASCADE
        ):
            return field.name
    return None


@cache
def delete_order() -> tuple[tuple[type[models.Model], str], ...]:
    """(model, tenant field) for every shop-owned model, in a delete order that never
    trips a PROTECT: a model goes before each model it protects and before every model
    that cascades into one it protects."""
    owned = {m: f for m in apps.get_models() if (f := _tenant_fk(m))}

    parents: dict[type[models.Model], set[type[models.Model]]] = {m: set() for m in owned}
    for model in owned:
        for field in model._meta.concrete_fields:
            if (
                isinstance(field, models.ForeignKey)
                and field.remote_field.on_delete is models.CASCADE
                and field.related_model in owned
                and field.related_model is not model
            ):
                parents[model].add(field.related_model)

    def cascade_sources(model):
        """The model and every owned model whose delete cascades into it."""
        seen, stack = {model}, [model]
        while stack:
            for parent in parents[stack.pop()]:
                if parent not in seen:
                    seen.add(parent)
                    stack.append(parent)
        return seen

    graph: dict[type[models.Model], set[type[models.Model]]] = {m: set() for m in owned}
    for model in owned:
        for field in model._meta.concrete_fields:
            if (
                isinstance(field, models.ForeignKey)
                and field.remote_field.on_delete in (models.PROTECT, models.RESTRICT)
                and field.related_model in owned
            ):
                for target in cascade_sources(field.related_model):
                    if target is not model:
                        graph[target].add(model)  # ``model`` is deleted first
    return tuple((m, owned[m]) for m in TopologicalSorter(graph).static_order())


def delete_shop(tenant: Tenant, *, confirm_slug: str, actor: User | None, request_id: str = "") -> dict:
    """Delete the shop and everything it owns. Raises ``ShopDeleteBlocked`` or
    ``ValueError`` (wrong confirm code). Audited ``tenant.delete``."""
    from apps.audit.services import record_audit

    if (confirm_slug or "").strip().lower() != tenant.slug:
        raise ValueError("Type the shop code exactly to confirm")

    with transaction.atomic():
        tenant = Tenant.objects.select_for_update().get(pk=tenant.pk)
        blocker = delete_blocker(tenant)
        if blocker:
            raise ShopDeleteBlocked(blocker)

        owner = (
            User.objects.filter(tenant=tenant, role=User.Role.OWNER).order_by("date_joined").first()
        )
        summary = {
            "slug": tenant.slug,
            "name": tenant.name,
            "status": tenant.status,
            "created_at": tenant.created_at.isoformat(),
            "owner_username": owner.login_name if owner else None,
        }
        deleted: Counter[str] = Counter()
        for model, field in delete_order():
            _, per_model = model._base_manager.filter(**{field: tenant}).delete()
            deleted.update({label: n for label, n in per_model.items() if n})

        plan = tenant.plan
        tenant_id = tenant.pk
        tenant.delete()
        if (
            plan is not None
            and plan.code == _plan_code_for_slug(summary["slug"])
            and not Tenant.objects.filter(plan=plan).exists()
        ):
            plan.delete()

        record_audit(
            action="tenant.delete",
            actor=actor,
            object_type="Tenant",
            object_id=str(tenant_id),
            request_id=request_id,
            payload={**summary, "deleted": dict(sorted(deleted.items()))},
        )
        media = Path(settings.MEDIA_ROOT) / "catalog" / str(tenant_id)
        transaction.on_commit(lambda: shutil.rmtree(media, ignore_errors=True))

    return {"id": str(tenant_id), "slug": summary["slug"], "deleted": True}
