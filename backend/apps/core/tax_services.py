"""Tax profile services — docs/v2/types/tax-profile.md."""
from __future__ import annotations

from decimal import Decimal

from django.db import transaction

from apps.core.models import TaxProfile, Tenant

FALLBACK_RATE = Decimal("5.00")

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


def tax_amount_halves(tax_amount: Decimal) -> tuple[Decimal, Decimal]:
    """Split combined tax ₹ into CGST + SGST (odd paisa on SGST)."""
    from decimal import ROUND_HALF_UP

    half = (tax_amount / Decimal("2")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return half, tax_amount - half


def _money(value: Decimal) -> Decimal:
    from decimal import ROUND_HALF_UP

    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def invoice_tax_display(*, tenant: Tenant, invoice) -> dict:
    """
    India GST bill closing lines (like cafe thermal receipt):

    Taxable value · GST total · SGST (x%) · CGST (x%) · Net

    Rates = half of combined GST % (default profile or weighted from lines).
    """
    tax_amount = invoice.tax_amount or Decimal("0")
    subtotal = invoice.subtotal or Decimal("0")
    discount = getattr(invoice, "discount_amount", None) or Decimal("0")
    service = getattr(invoice, "service_charge_amount", None) or Decimal("0")
    taxable = _money(subtotal - discount + service)

    profile = get_default_tax_profile(tenant)
    split = bool(profile and profile.split_halves)
    if not split:
        split = (tenant.currency_code or "INR").upper() == "INR"

    # Combined GST %: prefer weighted line rates, else default profile
    gst_rate = Decimal("0")
    lines = list(invoice.lines.all()) if hasattr(invoice, "lines") else []
    line_sub = sum((ln.line_subtotal for ln in lines), Decimal("0"))
    if line_sub > 0 and lines:
        weighted = sum(
            (ln.line_subtotal * (ln.tax_rate or Decimal("0")) for ln in lines),
            Decimal("0"),
        )
        gst_rate = _money(weighted / line_sub)
    elif profile:
        gst_rate = profile.rate_percent
    elif taxable > 0 and tax_amount > 0:
        gst_rate = _money(tax_amount / taxable * Decimal("100"))

    half_rate = _money(gst_rate / Decimal("2")) if gst_rate else Decimal("0.00")

    if split:
        cgst, sgst = tax_amount_halves(tax_amount)
        return {
            "tax_split_halves": True,
            "taxable_value": taxable,
            "gst_rate_percent": gst_rate,
            "cgst_rate_percent": half_rate,
            "sgst_rate_percent": half_rate,
            "cgst_amount": cgst,
            "sgst_amount": sgst,
            "gst_total": tax_amount,
        }
    return {
        "tax_split_halves": False,
        "taxable_value": taxable,
        "gst_rate_percent": gst_rate,
        "cgst_rate_percent": None,
        "sgst_rate_percent": None,
        "cgst_amount": None,
        "sgst_amount": None,
        "gst_total": tax_amount,
    }


def resolve_tax_rate(
    *,
    tenant: Tenant,
    menu_item=None,
    tax_rate: Decimal | None = None,
) -> Decimal:
    """
    Resolve combined GST % for an invoice line.

    Explicit tax_rate wins; then item profile; then tenant default; else 5%.
    """
    if tax_rate is not None:
        return tax_rate
    if menu_item is not None:
        profile = getattr(menu_item, "tax_profile", None)
        if profile is not None and profile.is_active:
            return profile.rate_percent
        # Lazy FK if only id loaded
        profile_id = getattr(menu_item, "tax_profile_id", None)
        if profile_id:
            p = TaxProfile.objects.for_tenant(tenant).filter(
                pk=profile_id, is_active=True
            ).first()
            if p:
                return p.rate_percent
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
