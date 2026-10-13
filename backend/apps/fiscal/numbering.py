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
MAX_NUMBER_LEN = 16  # CGST Rule 46(b)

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
    """
    Render a number that always fits Rule 46 (≤ 16 chars). Deterministic in its inputs.

    Normal form ``[SERIES-]{KIND}{FY}-{NNNN}``. The sequence is 4 digits and widens only
    past 9999. When the widened number would exceed 16 chars (only a branch series + BS/CN
    from 10000), the prefix is shortened step by step, never the counter:

    1. drop the dash after the branch series: ``KOCHCN2627-10000``;
    2. truncate the branch series from the right: ``KOCCN2627-100000``.

    The truncated forms cannot collide with another series because series are ≤ 4 chars
    and the FY is always 4 digits. Raises ``ValueError`` if nothing fits.
    """
    if value < 1:
        raise ValueError("Document number value must be ≥ 1")
    digits = f"{value:04d}"
    tail = f"{_KIND_PREFIX[doc_kind]}{financial_year}-{digits}"
    if not series:
        candidates = [tail]
    else:
        candidates = [f"{series}-{tail}"]
        candidates += [f"{series[:n]}{tail}" for n in range(len(series), 0, -1)]
    for number in candidates:
        if len(number) <= MAX_NUMBER_LEN:
            return number
    raise ValueError(f"Document number {tail!r} cannot fit {MAX_NUMBER_LEN} characters")


def _number_regex(*, doc_kind: str, series: str, financial_year: str) -> re.Pattern:
    """Matches the normal form and the shortened wide forms ``format_number`` emits."""
    if series:
        shortened = "|".join(re.escape(series[:n]) for n in range(len(series), 0, -1))
        head = rf"(?:{re.escape(series)}-|{shortened})"
    else:
        head = ""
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


def _existing_branch_series(tenant: Tenant, branch: Branch) -> str | None:
    return (
        DocumentSequence.objects.for_tenant(tenant)
        .filter(branch=branch)
        .exclude(series="")
        .order_by("created_at", "id")
        .values_list("series", flat=True)
        .first()
    )


def _series_for_branch(tenant: Tenant, branch: Branch) -> str:
    """
    The branch's series prefix. Once chosen it is fixed (the oldest sequence row of the
    branch wins). Choosing a new prefix locks the tenant row so two branches opening
    their first series concurrently cannot both pick the same prefix (which would make
    them share one counter); the losing transaction re-reads after the winner commits.
    """
    existing = _existing_branch_series(tenant, branch)
    if existing:
        return existing
    Tenant.objects.select_for_update().only("id").get(pk=tenant.pk)
    existing = _existing_branch_series(tenant, branch)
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
    # Shortened wide forms drop/truncate the series, so filter on the FY part only and
    # let the regex decide.
    needle = f"{_KIND_PREFIX[doc_kind]}{financial_year}-"
    if doc_kind == DocKind.CREDIT_NOTE:
        from apps.fiscal.models import CreditNote

        numbers = CreditNote.objects.for_tenant(tenant).filter(number__contains=needle)
    else:
        from apps.billing.models import Invoice

        numbers = Invoice.objects.for_tenant(tenant).filter(number__contains=needle)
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


def legacy_number_is_valid(*, invoice, doc_kind: str, series: str, financial_year: str) -> bool:
    """A pre-allocated (legacy, pre-close numbering) number may be kept only when it already
    belongs to the exact series the bill closes into: same kind, branch series and FY."""
    pattern = _number_regex(doc_kind=doc_kind, series=series, financial_year=financial_year)
    return bool(pattern.match(invoice.number or ""))


def assign_invoice_number(*, tenant: Tenant, invoice, request_id: str = "") -> list[str]:
    """
    Give a closing invoice its fiscal number (call inside ``close_invoice``'s transaction).
    Returns the changed field names; the caller saves them.

    * Provisional ``OPEN-…`` reference → next number in the series.
    * Legacy bill that was numbered at create (before close-time numbering): kept only if
      it already belongs to the series/FY the bill closes into (no hole is created).
      Otherwise — opened in an earlier FY, kind changed (e.g. now a bill of supply) or the
      branch series differs — it is re-numbered through the sequence so the number's FY
      always matches the invoice date. The old number is kept in ``notes`` and the audit
      log (``invoice.renumbered``).
    """
    from apps.billing.services import financial_year_label

    doc_kind = invoice_doc_kind(invoice)
    if not is_provisional_number(invoice.number):
        fy = financial_year_label(on=tenant_local_today(tenant))
        series_branch = invoice.branch if branch_has_own_series(tenant, invoice.branch) else None
        series = _series_for_branch(tenant, series_branch) if series_branch else ""
        if legacy_number_is_valid(
            invoice=invoice, doc_kind=doc_kind, series=series, financial_year=fy
        ):
            invoice.series = series
            invoice.financial_year = fy
            return ["series", "financial_year"]
    old_number = invoice.number
    doc = next_document_number(tenant=tenant, doc_kind=doc_kind, branch=invoice.branch)
    invoice.number = doc.number
    invoice.series = doc.series
    invoice.financial_year = doc.financial_year
    fields = ["number", "series", "financial_year"]
    if not is_provisional_number(old_number):
        note = f"Legacy ref {old_number} renumbered {doc.number} at close"
        invoice.notes = f"{invoice.notes}\n{note}".strip() if invoice.notes else note
        fields.append("notes")
        from apps.audit.services import record_audit

        record_audit(
            action="invoice.renumbered",
            tenant=tenant,
            object_type="invoice",
            object_id=str(invoice.pk),
            request_id=request_id,
            payload={"old_number": old_number, "new_number": doc.number},
        )
    return fields
