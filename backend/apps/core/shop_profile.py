"""Shop legal profile (bill header) — docs/v2/types/shop-profile.md.

Tenant holds the shop's legal details; a Branch may override GSTIN / FSSAI / state /
phone / address. ``resolve_supplier`` returns the effective details used on bills.
"""
from __future__ import annotations

from django.db import transaction

from apps.core import gst
from apps.core.models import Branch, Tenant

# Writable tenant fields → max length (validation of format happens below).
TENANT_PROFILE_FIELDS: dict[str, int] = {
    "legal_name": 255,
    "gstin": 15,
    "fssai_license": 14,
    "tax_regime": 24,
    "state_code": 2,
    "address_line1": 255,
    "address_line2": 255,
    "city": 128,
    "pincode": 10,
    "phone": 32,
    "bill_footer": 500,
    "upi_vpa": 128,
    "upi_payee_name": 128,
}

BRANCH_LEGAL_FIELDS = ("gstin", "fssai_license", "state_code", "phone", "address")

REGIME_HELP = {
    Tenant.TaxRegime.REGULAR: (
        "Most standalone restaurants and cafés. GST 5% on food (2.5% CGST + 2.5% SGST), "
        "no input tax credit. Bills are Tax Invoices."
    ),
    Tenant.TaxRegime.SPECIFIED_PREMISES: (
        "Restaurants inside a hotel where any room is priced above ₹7,500 a night "
        "(or that opted in). GST 18% with input tax credit. Bills are Tax Invoices."
    ),
    Tenant.TaxRegime.COMPOSITION: (
        "Small businesses registered under the Composition Scheme. You pay a flat tax "
        "yourself and must NOT charge GST to customers. Bills are Bills of Supply."
    ),
    Tenant.TaxRegime.UNREGISTERED: (
        "No GSTIN: yearly turnover is under the GST registration limit (₹20 lakh for "
        "restaurants in most states, ₹10 lakh in a few). No GST is charged or printed; "
        "bills print as BILL. If you have a GSTIN, choose one of the options above."
    ),
}

UNREGISTERED_GSTIN_ERROR = (
    "A shop that is not GST registered has no GSTIN. Clear the GSTIN, or choose "
    "Regular or Composition if the shop is registered."
)


def tenant_profile_dict(tenant: Tenant) -> dict:
    data = {field: getattr(tenant, field) or "" for field in TENANT_PROFILE_FIELDS}
    data["name"] = tenant.name
    data["state_name"] = gst.state_name(tenant.state_code)
    data["currency_code"] = tenant.currency_code
    data["timezone"] = tenant.timezone
    data["missing"] = missing_profile_fields(tenant)
    return data


def missing_profile_fields(tenant: Tenant) -> list[str]:
    """Fields a legally valid Indian bill needs that the shop hasn't filled yet."""
    missing: list[str] = []
    if (tenant.currency_code or "INR").upper() != "INR":
        return missing
    if not tenant.legal_name:
        missing.append("legal_name")
    if not tenant.gstin and tenant.tax_regime != Tenant.TaxRegime.UNREGISTERED:
        missing.append("gstin")
    if not tenant.fssai_license:
        missing.append("fssai_license")
    if not tenant.state_code:
        missing.append("state_code")
    if not tenant.address_line1:
        missing.append("address_line1")
    return missing


class ProfileValidationError(ValueError):
    """Carries per-field messages so the UI can show them inline."""

    def __init__(self, errors: dict[str, str]):
        self.errors = errors
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))


def _clean_tenant_values(tenant: Tenant, data: dict) -> dict:
    errors: dict[str, str] = {}
    cleaned: dict = {}
    for field, max_len in TENANT_PROFILE_FIELDS.items():
        if field not in data:
            continue
        raw = data.get(field)
        if raw is None:
            raw = ""
        if not isinstance(raw, str):
            errors[field] = "Must be text"
            continue
        value = raw.strip()
        if len(value) > max_len:
            errors[field] = f"Max {max_len} characters"
            continue
        cleaned[field] = value

    state = cleaned.get("state_code", tenant.state_code)
    try:
        if "state_code" in cleaned:
            state = gst.validate_state_code(cleaned["state_code"])
            cleaned["state_code"] = state
    except ValueError as exc:
        errors["state_code"] = str(exc)
        state = ""

    validators = {
        "fssai_license": gst.validate_fssai,
        "upi_vpa": gst.validate_upi_vpa,
        "pincode": gst.validate_pincode,
    }
    for field, fn in validators.items():
        if field in cleaned:
            try:
                cleaned[field] = fn(cleaned[field])
            except ValueError as exc:
                errors[field] = str(exc)

    if "tax_regime" in cleaned:
        if cleaned["tax_regime"] not in Tenant.TaxRegime.values:
            errors["tax_regime"] = (
                "Choose regular, specified_premises, composition or unregistered"
            )

    # GSTIN is checked against the (new or existing) state code.
    if ("gstin" in cleaned or "state_code" in cleaned) and "state_code" not in errors:
        try:
            normalized = gst.validate_gstin(
                cleaned.get("gstin", tenant.gstin), state_code=state or None
            )
            if "gstin" in cleaned:
                cleaned["gstin"] = normalized
            if normalized and not state:
                cleaned["state_code"] = normalized[:2]
        except ValueError as exc:
            errors["gstin"] = str(exc)

    # Not registered means no GSTIN anywhere on the bill: not the shop's, not a branch's.
    regime = cleaned.get("tax_regime", tenant.tax_regime)
    if regime == Tenant.TaxRegime.UNREGISTERED and "tax_regime" not in errors:
        if "gstin" not in errors and cleaned.get("gstin", tenant.gstin):
            errors["gstin"] = UNREGISTERED_GSTIN_ERROR
        elif Branch.objects.filter(tenant=tenant).exclude(gstin="").exists():
            errors["tax_regime"] = (
                "A branch still has its own GSTIN (Admin → Branches → Bill details). "
                "Clear it before choosing Not GST registered."
            )

    if errors:
        raise ProfileValidationError(errors)
    return cleaned


@transaction.atomic
def update_shop_profile(*, tenant: Tenant, data: dict) -> Tenant:
    cleaned = _clean_tenant_values(tenant, data)
    if not cleaned:
        return tenant
    for field, value in cleaned.items():
        setattr(tenant, field, value)
    tenant.save(update_fields=list(cleaned.keys()))
    return tenant


def clean_branch_legal(*, tenant: Tenant, branch: Branch | None, data: dict) -> dict:
    """Validate branch override fields (blank = inherit from shop)."""
    errors: dict[str, str] = {}
    cleaned: dict = {}
    for field in BRANCH_LEGAL_FIELDS:
        if field in data:
            raw = data.get(field)
            cleaned[field] = (raw or "").strip() if isinstance(raw, str) else ""
    if "state_code" in cleaned:
        try:
            cleaned["state_code"] = gst.validate_state_code(cleaned["state_code"])
        except ValueError as exc:
            errors["state_code"] = str(exc)
    if "fssai_license" in cleaned:
        try:
            cleaned["fssai_license"] = gst.validate_fssai(cleaned["fssai_license"])
        except ValueError as exc:
            errors["fssai_license"] = str(exc)
    if "phone" in cleaned and len(cleaned["phone"]) > 32:
        errors["phone"] = "Max 32 characters"
    if "address" in cleaned and len(cleaned["address"]) > 512:
        errors["address"] = "Max 512 characters"
    if ("gstin" in cleaned or "state_code" in cleaned) and "state_code" not in errors:
        state = cleaned.get("state_code", branch.state_code if branch else "") or ""
        try:
            normalized = gst.validate_gstin(
                cleaned.get("gstin", branch.gstin if branch else ""),
                state_code=state or None,
            )
            if "gstin" in cleaned:
                cleaned["gstin"] = normalized
            if normalized and not state:
                cleaned["state_code"] = normalized[:2]
        except ValueError as exc:
            errors["gstin"] = str(exc)
    if (
        cleaned.get("gstin")
        and "gstin" not in errors
        and tenant.tax_regime == Tenant.TaxRegime.UNREGISTERED
    ):
        errors["gstin"] = UNREGISTERED_GSTIN_ERROR
    if errors:
        raise ProfileValidationError(errors)
    return cleaned


def _tenant_address_lines(tenant: Tenant) -> list[str]:
    lines = [tenant.address_line1, tenant.address_line2]
    city_pin = " - ".join(x for x in (tenant.city, tenant.pincode) if x)
    lines.append(city_pin)
    return [ln.strip() for ln in lines if ln and ln.strip()]


def resolve_supplier(tenant: Tenant, branch: Branch | None = None) -> dict:
    """Effective legal details for a bill (branch overrides win over the shop's)."""
    b = branch
    state_code = (b.state_code if b and b.state_code else "") or tenant.state_code or ""
    gstin = (b.gstin if b and b.gstin else "") or tenant.gstin or ""
    if not state_code and gstin:
        state_code = gstin[:2]
    if tenant.tax_regime == Tenant.TaxRegime.UNREGISTERED:
        gstin = ""  # validation keeps it blank; never print one on a no-GST bill
    if b and b.address:
        address_lines = [ln.strip() for ln in b.address.splitlines() if ln.strip()]
    else:
        address_lines = _tenant_address_lines(tenant)
    return {
        "legal_name": tenant.legal_name or tenant.name,
        "trade_name": tenant.name,
        "branch_name": b.name if b and not b.is_default else "",
        "gstin": gstin,
        "fssai_license": (b.fssai_license if b and b.fssai_license else "")
        or tenant.fssai_license
        or "",
        "address_lines": address_lines,
        "state_code": state_code,
        "state_name": gst.state_name(state_code),
        "phone": (b.phone if b and b.phone else "") or tenant.phone or "",
        "tax_regime": tenant.tax_regime or Tenant.TaxRegime.REGULAR,
        "bill_footer": tenant.bill_footer or "",
        "currency_code": tenant.currency_code or "INR",
        "timezone": tenant.timezone or "Asia/Kolkata",
    }
