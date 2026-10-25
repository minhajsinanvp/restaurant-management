"""Tax profile services — docs/v2/types/tax-profile.md."""
from __future__ import annotations

from decimal import Decimal

from django.db import transaction

from apps.core.models import TaxProfile, Tenant

FALLBACK_RATE = Decimal("5.00")
SPECIFIED_PREMISES_RATE = Decimal("18.00")

DEFAULT_SLABS = (
    ("gst_0", "GST 0%", Decimal("0.00"), False),
    ("gst_5", "GST 5%", Decimal("5.00"), True),
    ("gst_12", "GST 12%", Decimal("12.00"), False),
    ("gst_18", "GST 18%", Decimal("18.00"), False),
)


@transaction.atomic
def seed_tax_profiles(tenant: Tenant) -> list[TaxProfile]:
    """Idempotent GST slabs for a new (or existing) tenant."""
    created: list[TaxProfile] = []
    for code, name, rate, is_default in DEFAULT_SLABS:
        obj, was_created = TaxProfile.objects.get_or_create(
            tenant=tenant,
            code=code,
            defaults={
                "name": name,
                "rate_percent": rate,
                "is_default": is_default,
                "split_halves": True,
                "is_active": True,
            },
        )
        if was_created:
            created.append(obj)
        elif is_default and not TaxProfile.objects.for_tenant(tenant).filter(
            is_default=True
        ).exists():
            obj.is_default = True
            obj.save(update_fields=["is_default", "updated_at"])
    # Ensure exactly one default if any profiles exist
    ensure_one_default(tenant)
    return created


def ensure_one_default(tenant: Tenant) -> TaxProfile | None:
    qs = TaxProfile.objects.for_tenant(tenant).filter(is_active=True)
    defaults = list(qs.filter(is_default=True))
    if len(defaults) == 1:
        return defaults[0]
    if len(defaults) > 1:
        keep = defaults[0]
        TaxProfile.objects.for_tenant(tenant).exclude(pk=keep.pk).filter(
            is_default=True
        ).update(is_default=False)
        return keep
    first = qs.order_by("rate_percent").first()
    if first:
        first.is_default = True
        first.save(update_fields=["is_default", "updated_at"])
        return first
    return None


def get_default_tax_profile(tenant: Tenant) -> TaxProfile | None:
    return (
        TaxProfile.objects.for_tenant(tenant)
        .filter(is_active=True, is_default=True)
        .first()
    )


def _money(value: Decimal) -> Decimal:
    from decimal import ROUND_HALF_UP

    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def invoice_tax_display(*, tenant: Tenant, invoice) -> dict:
    """
    Legacy summary keys for the POS bill panel + print agent, derived from the
    per-line GST stored by ``apps.billing.legal.apply_tax`` (never re-computed here).

    ``gst_rate_percent`` is the single rate when all taxed lines share one, else the
    taxable-weighted average (display only — use the per-rate summary for returns).
    """
    lines = list(invoice.lines.all()) if hasattr(invoice, "lines") else []
    tax_amount = invoice.tax_amount or Decimal("0")
    taxable = _money(sum((ln.taxable_value for ln in lines), Decimal("0")))
    cgst = _money(sum((ln.cgst_amount for ln in lines), Decimal("0")))
    sgst = _money(sum((ln.sgst_amount for ln in lines), Decimal("0")))
    igst = _money(sum((ln.igst_amount for ln in lines), Decimal("0")))

    taxed = [ln for ln in lines if ln.line_tax and ln.line_tax > 0]
    rates = {ln.tax_rate for ln in taxed}
    if len(rates) == 1:
        gst_rate = _money(next(iter(rates)))
    elif taxed:
        base = sum((ln.taxable_value for ln in taxed), Decimal("0"))
        weighted = sum((ln.taxable_value * ln.tax_rate for ln in taxed), Decimal("0"))
        gst_rate = _money(weighted / base) if base > 0 else Decimal("0.00")
    else:
        gst_rate = Decimal("0.00")

    split = (cgst > 0 or sgst > 0) and igst == 0
    half_rate = _money(gst_rate / Decimal("2")) if split else None
    return {
        "tax_split_halves": split,
        "taxable_value": taxable,
        "gst_rate_percent": gst_rate,
        "cgst_rate_percent": half_rate,
        "sgst_rate_percent": half_rate,
        "cgst_amount": cgst if split else None,
        "sgst_amount": sgst if split else None,
        "igst_amount": igst,
        "gst_total": tax_amount,
    }


def resolve_tax_rate(
    *,
    tenant: Tenant,
    menu_item=None,
    tax_rate: Decimal | None = None,
    shop_rate: Decimal | None = None,
) -> Decimal:
    """
    Resolve combined GST % for an invoice line.

    Explicit tax_rate wins; then item profile; then the shop's rate (``shop_tax_rate``).
    ``shop_rate``: that shop rate when the caller already looked it up — the open-orders
    bill preview prices many lines with one lookup (quick-bill.md § Open orders screen).
    """
    if tax_rate is not None:
        return tax_rate
    if menu_item is not None:
        profile = getattr(menu_item, "tax_profile", None)
        if profile is not None and profile.is_active:
            return profile.rate_percent
        # Lazy FK if only id loaded. A loaded inactive profile needs no second look (the
        # same row is still inactive), so prefetched items cost no query per line.
        profile_id = getattr(menu_item, "tax_profile_id", None)
        if profile_id and profile is None:
            p = TaxProfile.objects.for_tenant(tenant).filter(
                pk=profile_id, is_active=True
            ).first()
            if p:
                return p.rate_percent
    return shop_rate if shop_rate is not None else shop_tax_rate(tenant)


def shop_tax_rate(tenant: Tenant) -> Decimal:
    """The rate of a line whose item has no active tax profile: 18% when the shop is in
    specified premises; then the shop's default profile; else 5%."""
    if getattr(tenant, "tax_regime", "") == "specified_premises":
        # Restaurant service in specified premises is 18% (with ITC).
        return SPECIFIED_PREMISES_RATE
    default = get_default_tax_profile(tenant)
    if default:
        return default.rate_percent
    return FALLBACK_RATE


@transaction.atomic
def create_tax_profile(
    *,
    tenant: Tenant,
    code: str,
    name: str,
    rate_percent: Decimal,
    split_halves: bool = True,
    set_default: bool = False,
) -> TaxProfile:
    code = (code or "").strip().lower().replace(" ", "_")
    if not code:
        raise ValueError("code required")
    if rate_percent < 0 or rate_percent > Decimal("100"):
        raise ValueError("rate_percent must be 0–100")
    profile = TaxProfile.objects.create(
        tenant=tenant,
        code=code[:64],
        name=name.strip()[:128],
        rate_percent=rate_percent,
        split_halves=split_halves,
        is_default=False,
        is_active=True,
    )
    if set_default:
        set_default_tax_profile(tenant=tenant, profile=profile)
    return profile


@transaction.atomic
def update_tax_profile(
    *,
    tenant: Tenant,
    profile: TaxProfile,
    name: str | None = None,
    rate_percent: Decimal | None = None,
    split_halves: bool | None = None,
    is_active: bool | None = None,
) -> TaxProfile:
    if profile.tenant_id != tenant.id:
        raise ValueError("Tax profile tenant mismatch")
    fields: list[str] = []
    if name is not None:
        profile.name = name.strip()[:128]
        fields.append("name")
    if rate_percent is not None:
        if rate_percent < 0 or rate_percent > Decimal("100"):
            raise ValueError("rate_percent must be 0–100")
        profile.rate_percent = rate_percent
        fields.append("rate_percent")
    if split_halves is not None:
        profile.split_halves = split_halves
        fields.append("split_halves")
    if is_active is not None:
        if not is_active and profile.is_default:
            raise ValueError("Cannot deactivate the default tax profile — set another default first")
        profile.is_active = is_active
        fields.append("is_active")
    if fields:
        profile.save(update_fields=[*fields, "updated_at"])
    return profile


@transaction.atomic
def set_default_tax_profile(*, tenant: Tenant, profile: TaxProfile) -> TaxProfile:
    if profile.tenant_id != tenant.id:
        raise ValueError("Tax profile tenant mismatch")
    if not profile.is_active:
        raise ValueError("Cannot set inactive profile as default")
    TaxProfile.objects.for_tenant(tenant).filter(is_default=True).update(
        is_default=False
    )
    profile.is_default = True
    profile.save(update_fields=["is_default", "updated_at"])
    return profile
