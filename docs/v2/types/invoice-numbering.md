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
- Legacy bills that already hold a `2627-0001` style number keep it when they close.

## Formats
| Kind | Shop series | Branch with own GSTIN |
|---|---|---|
| Tax invoice (`invoice`) | `2627-0001` | `KOCH-2627-0001` |
| Bill of supply (`bill_of_supply`, composition) | `BS2627-0001` | `KOCH-BS2627-0001` |
| Credit note (`credit_note`) | `CN2627-0001` | `KOCH-CN2627-0001` |

- FY label `YYyy` from the date in the **shop timezone**, India FY 1 Apr → 31 Mar. Resets every FY.
- 4-digit sequence; widens past 9999 (only then can a branch credit note exceed 16 chars).
- Kind comes from `Invoice.document_type` at close (`bill_of_supply` → BS series).

## Series per branch
A branch has its own series only when it is **not the default branch** and `branch.gstin` is set and
differs from `tenant.gstin`. Prefix = first 4 letters/digits of `branch.code` (upper-case); collisions
with another branch fall back to `KOC1`, `KOC2`, … The prefix is stored on `DocumentSequence.series`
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
