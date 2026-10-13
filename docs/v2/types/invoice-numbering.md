# Invoice numbering — gapless fiscal series

Code: `backend/apps/fiscal/numbering.py` (`next_document_number`), model `fiscal.DocumentSequence`.
Law: CGST Rule 46 — consecutive serial, ≤ 16 chars, unique per GSTIN × financial year;
voids/cancellations must not leave holes. Section 34 credit notes use their own series.

## Decision: the number is assigned at **close**
- An open bill gets a provisional reference `OPEN-<12 hex>` (not a fiscal number). POS shows it as-is.
- `close_invoice` allocates the fiscal number inside its transaction, after `freeze_at_close`.
- Discarding an open bill (→ `void`) never consumes a number, so the issued series has no gaps.
- Why: POS opens many bills that are later discarded (back to floor, re-split seats) and offline
  `client_uuid` bills are created on replay; numbering at create would either burn numbers or fill the
  series with VOID rows. The invoice date (`closed_at`) and FY then always match the number.
- **Legacy pre-numbered OPEN bills** (numbered at create by the old code) — `fiscal.numbering.assign_invoice_number`:
  - kept only if the number already belongs to the exact series the bill closes into (same kind, branch
    series and FY as the close date) — re-using it leaves no hole;
  - otherwise (opened in an earlier FY, kind changed e.g. now a bill of supply, branch series differs)
    re-numbered through the sequence so the number's FY always matches the invoice date. The old number is
    appended to `Invoice.notes` (`Legacy ref <old> renumbered <new> at close`) and audited as
    `invoice.renumbered {old_number, new_number}`. The old number's FY may be left with a hole — unavoidable
    for a number the old code handed out before close-time numbering existed.

## Formats
| Kind | Shop series | Branch with own GSTIN |
|---|---|---|
| Tax invoice (`invoice`) | `2627-0001` | `KOCH-2627-0001` |
| Bill of supply (`bill_of_supply`, composition) | `BS2627-0001` | `KOCH-BS2627-0001` |
| Credit note (`credit_note`) | `CN2627-0001` | `KOCH-CN2627-0001` |

- FY label `YYyy` from the date in the **shop timezone**, India FY 1 Apr → 31 Mar. Resets every FY.
- 4-digit sequence; widens only past 9999. **Always ≤ 16 chars (Rule 46)**: when a widened number would not
  fit (only branch series + BS/CN from 10000), `format_number` shortens the *prefix*, never the counter,
  deterministically: (1) drop the dash after the branch series → `KOCHCN2627-10000`; (2) truncate the
  branch series from the right → `KOCCN2627-100000`. Raises if nothing fits. Seeding (`_max_issued_value`)
  recognises the shortened forms. Theoretical clash: two branch series sharing their first 3 chars would
  both truncate the same way only beyond 99,999 BS/CN in one FY — the tenant-unique number constraint
  would then fail the close loudly rather than duplicate.
- Kind comes from `Invoice.document_type` at close (`bill_of_supply` → BS series).

## Series per branch
A branch has its own series only when it is **not the default branch** and `branch.gstin` is set and
differs from `tenant.gstin`. Prefix = first 4 letters/digits of `branch.code` (upper-case); collisions
with another branch fall back to `KOC1`, `KOC2`, … Once chosen the prefix is fixed (oldest sequence row of
the branch). Choosing a **new** prefix locks the tenant row (`select_for_update`) and re-checks, so two
branches opening their first series at once can't pick the same prefix and share a counter. The prefix is stored on `DocumentSequence.series`
and copied to `Invoice.series` / `CreditNote.series`. Everything else uses the shop series (`series=""`).

## Concurrency
- `DocumentSequence(tenant, doc_kind, series, financial_year)` is unique; `next_value` is read with
  `select_for_update` inside the caller's `transaction.atomic` (raises if called outside one).
- First use of a series: create in a savepoint; a concurrent creator's `IntegrityError` is swallowed and
  the row is re-read under lock. New counters self-seed from the highest number already used.
- Rollback of the close/credit note rolls back the increment → gapless.
- Data migration `fiscal.0002` seeds counters from existing `YYYY-NNNN` invoice numbers.
- Tested with real parallel transactions (`apps/fiscal/tests/test_numbering.py`).

`Invoice.series` / `financial_year` are filled at close.
