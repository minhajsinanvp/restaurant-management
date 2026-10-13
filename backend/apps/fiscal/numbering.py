"""Gapless, race-safe document numbers — docs/v2/types/invoice-numbering.md.

Formats (Rule 46: ≤16 chars, unique per GSTIN × FY, consecutive):

* tax invoice     ``2627-0001``          (branch with own GSTIN: ``KOCH-2627-0001``)
* bill of supply  ``BS2627-0001``        (``KOCH-BS2627-0001``)
* credit note     ``CN2627-0001``        (``KOCH-CN2627-0001``)

Open (unpaid) bills carry a provisional reference ``OPEN-<12 hex>`` and receive their
fiscal number only when they are closed, so discarded bills never burn a number.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.models import Branch, Tenant
from apps.fiscal.models import DocKind, DocumentSequence

PROVISIONAL_PREFIX = "OPEN-"
SERIES_MAX_LEN = 4

_KIND_PREFIX = {
    DocKind.INVOICE: "",
    DocKind.BILL_OF_SUPPLY: "BS",
    DocKind.CREDIT_NOTE: "CN",
}


@dataclass(frozen=True)
class DocumentNumber:
    number: str
    series: str
    financial_year: str
    value: int


def tenant_local_today(tenant: Tenant) -> date:
    try:
        tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")
    return timezone.now().astimezone(tz).date()


def provisional_number(invoice_id) -> str:
    """Reference shown on an open bill until it is closed (not a fiscal number)."""
    return f"{PROVISIONAL_PREFIX}{invoice_id.hex[:12].upper()}"


def is_provisional_number(number: str | None) -> bool:
    return not number or number.startswith(PROVISIONAL_PREFIX)


def format_number(*, doc_kind: str, series: str, financial_year: str, value: int) -> str:
    width = 4 if value < 10000 else len(str(value))
    head = f"{series}-" if series else ""
    return f"{head}{_KIND_PREFIX[doc_kind]}{financial_year}-{value:0{width}d}"


def _number_regex(*, doc_kind: str, series: str, financial_year: str) -> re.Pattern:
    head = f"{re.escape(series)}-" if series else ""
    return re.compile(rf"^{head}{_KIND_PREFIX[doc_kind]}{financial_year}-(\d+)$")


def branch_has_own_series(tenant: Tenant, branch: Branch | None) -> bool:
    """
    A branch gets its own series only when it is registered under a different GSTIN
    than the shop (non-default branch, ``branch.gstin`` set and ≠ ``tenant.gstin``).
    """
    if branch is None or branch.is_default:
        return False
    gstin = (branch.gstin or "").strip().upper()
    return bool(gstin) and gstin != (tenant.gstin or "").strip().upper()


def _series_for_branch(tenant: Tenant, branch: Branch) -> str:
    existing = (
        DocumentSequence.objects.for_tenant(tenant)
        .filter(branch=branch)
        .exclude(series="")
        .values_list("series", flat=True)
        .first()
    )
    if existing:
        return existing
    taken = set(
        DocumentSequence.objects.for_tenant(tenant)
        .exclude(branch=branch)
        .exclude(series="")
        .values_list("series", flat=True)
    )
    base = re.sub(r"[^A-Z0-9]", "", (branch.code or "").upper()) or "BR"
    candidate = base[:SERIES_MAX_LEN]
    n = 1
    while candidate in taken:
        suffix = str(n)
        candidate = f"{base[: SERIES_MAX_LEN - len(suffix)]}{suffix}"
        n += 1
    return candidate


def _max_issued_value(*, tenant: Tenant, doc_kind: str, series: str, financial_year: str) -> int:
    """Highest number already used in this series (seeds a brand-new counter safely)."""
    pattern = _number_regex(doc_kind=doc_kind, series=series, financial_year=financial_year)
    head = f"{series}-" if series else ""
    prefix = f"{head}{_KIND_PREFIX[doc_kind]}{financial_year}-"
    if doc_kind == DocKind.CREDIT_NOTE:
        from apps.fiscal.models import CreditNote

        numbers = CreditNote.objects.for_tenant(tenant).filter(number__startswith=prefix)
    else:
        from apps.billing.models import Invoice

        numbers = Invoice.objects.for_tenant(tenant).filter(number__startswith=prefix)
    best = 0
    for number in numbers.values_list("number", flat=True):
        m = pattern.match(number)
        if m:
            best = max(best, int(m.group(1)))
    return best


def _locked_sequence(
    *, tenant: Tenant, branch: Branch | None, doc_kind: str, series: str, financial_year: str
) -> DocumentSequence:
    qs = DocumentSequence.objects.select_for_update().filter(
        tenant=tenant, doc_kind=doc_kind, series=series, financial_year=financial_year
    )
    seq = qs.first()
    if seq is not None:
        return seq
    seed = _max_issued_value(
        tenant=tenant, doc_kind=doc_kind, series=series, financial_year=financial_year
    )
    try:
        with transaction.atomic():  # savepoint: a concurrent creator wins the race
            DocumentSequence.objects.create(
                tenant=tenant,
                branch=branch,
                doc_kind=doc_kind,
                series=series,
                financial_year=financial_year,
                next_value=seed + 1,
            )
    except IntegrityError:
        pass
    return qs.get()


def next_document_number(
    *,
    tenant: Tenant,
    doc_kind: str,
    branch: Branch | None = None,
    on: date | None = None,
) -> DocumentNumber:
    """
    Allocate the next number. MUST run inside the caller's ``transaction.atomic`` so the
    counter row stays locked until the document is saved (gapless: rollback = no gap).
    """
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("next_document_number must run inside transaction.atomic()")
    if doc_kind not in _KIND_PREFIX:
        raise ValueError(f"Unknown document kind {doc_kind!r}")
    from apps.billing.services import financial_year_label

    fy = financial_year_label(on=on or tenant_local_today(tenant))
    series_branch = branch if branch_has_own_series(tenant, branch) else None
    series = _series_for_branch(tenant, series_branch) if series_branch else ""
    seq = _locked_sequence(
        tenant=tenant,
        branch=series_branch,
        doc_kind=doc_kind,
        series=series,
        financial_year=fy,
    )
    value = seq.next_value
    seq.next_value = value + 1
    seq.save(update_fields=["next_value", "updated_at"])
    return DocumentNumber(
        number=format_number(doc_kind=doc_kind, series=series, financial_year=fy, value=value),
        series=series,
        financial_year=fy,
        value=value,
    )


def invoice_doc_kind(invoice) -> str:
    document_type = getattr(invoice, "document_type", "") or ""
    return DocKind.BILL_OF_SUPPLY if document_type == "bill_of_supply" else DocKind.INVOICE
