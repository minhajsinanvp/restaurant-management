"""Branch write helpers — see docs/v2/types/branches.md."""
from __future__ import annotations

from django.db import transaction
from django.utils.text import slugify

from apps.core.models import Branch, Tenant


def ensure_default_branch(*, tenant: Tenant) -> Branch:
    """Idempotent: every tenant gets an active default branch."""
    existing = (
        Branch.objects.filter(tenant=tenant, is_default=True, is_active=True)
        .order_by("created_at")
        .first()
    )
    if existing:
        return existing
    any_default = Branch.objects.filter(tenant=tenant, is_default=True).first()
    if any_default:
        any_default.is_active = True
        any_default.save(update_fields=["is_active", "updated_at"])
        return any_default
    first = Branch.objects.filter(tenant=tenant).order_by("created_at").first()
    if first:
        first.is_default = True
        first.is_active = True
        first.save(update_fields=["is_default", "is_active", "updated_at"])
        return first
    return Branch.objects.create(
        tenant=tenant,
        code="main",
        name=tenant.name or "Main",
        is_default=True,
        is_active=True,
    )


def list_branches(tenant: Tenant, *, active_only: bool = True):
    qs = Branch.objects.filter(tenant=tenant)
    if active_only:
        qs = qs.filter(is_active=True)
    return qs


def get_branch_for_tenant(
    tenant: Tenant, *, branch_id=None, branch_code: str | None = None
) -> Branch | None:
    qs = Branch.objects.filter(tenant=tenant, is_active=True)
    if branch_id:
        return qs.filter(pk=branch_id).first()
    if branch_code:
        return qs.filter(code=branch_code.strip()).first()
    return None


def resolve_request_branch(tenant: Tenant | None, *, branch_id=None, branch_code=None) -> Branch | None:
    if tenant is None:
        return None
    found = get_branch_for_tenant(
        tenant, branch_id=branch_id, branch_code=branch_code
    )
    if found:
        return found
    return ensure_default_branch(tenant=tenant)


def scope_to_branch(qs, branch: Branch | None):
    """Filter queryset that has a `branch` FK. No-op if branch is None."""
    if branch is None:
        return qs
    return qs.filter(branch=branch)


@transaction.atomic
def create_branch(
    *,
    tenant: Tenant,
    code: str,
    name: str = "",
    address: str = "",
    make_default: bool = False,
) -> Branch:
    code = slugify(code or name) or "branch"
    if Branch.objects.filter(tenant=tenant, code=code).exists():
        raise ValueError("Branch code already exists")
    active_count = Branch.objects.filter(tenant=tenant, is_active=True).count()
    if active_count >= 1 and not tenant.has_feature("tenant.branches"):
        raise ValueError(
            "Plan does not include multi-branch — enable feature tenant.branches"
        )
    branch = Branch.objects.create(
        tenant=tenant,
        code=code[:64],
        name=(name or code).strip()[:255],
        address=(address or "").strip()[:512],
        is_default=False,
        is_active=True,
    )
    if make_default or active_count == 0:
        set_default_branch(tenant=tenant, branch=branch)
        branch.refresh_from_db()
    return branch


@transaction.atomic
def update_branch(*, tenant: Tenant, branch: Branch, fields: dict) -> Branch:
    if branch.tenant_id != tenant.id:
        raise ValueError("Branch tenant mismatch")
    update_fields: list[str] = ["updated_at"]
    if "name" in fields:
        branch.name = (fields["name"] or branch.code).strip()[:255]
        update_fields.append("name")
    if "address" in fields:
        branch.address = (fields.get("address") or "").strip()[:512]
        update_fields.append("address")
    for legal_field in ("gstin", "fssai_license", "state_code", "phone"):
        # Pre-validated by shop_profile.clean_branch_legal (blank = use shop's value)
        if legal_field in fields:
            setattr(branch, legal_field, (fields.get(legal_field) or "").strip())
            update_fields.append(legal_field)
    if "is_active" in fields:
        want = bool(fields["is_active"])
        if not want and branch.is_default:
            raise ValueError("Cannot deactivate the default branch — set another default first")
        branch.is_active = want
        update_fields.append("is_active")
    if "code" in fields:
        code = slugify(fields["code"] or "") or branch.code
        clash = (
            Branch.objects.filter(tenant=tenant, code=code)
            .exclude(pk=branch.pk)
            .exists()
        )
        if clash:
            raise ValueError("Branch code already exists")
        branch.code = code[:64]
        update_fields.append("code")
    branch.save(update_fields=update_fields)
    return branch


@transaction.atomic
def set_default_branch(*, tenant: Tenant, branch: Branch) -> Branch:
    if branch.tenant_id != tenant.id:
        raise ValueError("Branch tenant mismatch")
    if not branch.is_active:
        raise ValueError("Default branch must be active")
    Branch.objects.filter(tenant=tenant, is_default=True).exclude(pk=branch.pk).update(
        is_default=False
    )
    branch.is_default = True
    branch.is_active = True
    branch.save(update_fields=["is_default", "is_active", "updated_at"])
    return branch
