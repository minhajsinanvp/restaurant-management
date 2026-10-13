# Tax profile — MeelMate ERP V2

Replace hardcode 5% GST with tenant tax slabs. Combined rate on lines for MVP; receipt can show CGST/SGST halves.

Feature key: `billing.pos`

## Concept

Each cafe keeps named **tax profiles** (GST slabs). One is **default**. Menu items may override. Billing resolves rate when adding invoice lines.

## TaxProfile

```
TaxProfile {
  id: UUID
  tenant_id: UUID
  code: string              # slug, e.g. "gst_5"
  name: string              # "GST 5%"
  rate_percent: Decimal     # combined CGST+SGST, e.g. 5.00
  split_halves: bool        # receipt: show CGST/SGST = rate/2 each (default true)
  is_default: bool          # exactly one active default per tenant (enforced in service)
  is_active: bool
  created_at / updated_at
}
```

## Resolve order

1. Explicit `tax_rate` on `add_invoice_line` (API override) if provided  
2. Else `menu_item.tax_profile.rate_percent` if set and active  
3. Else **18%** when the shop's `tax_regime = specified_premises` (shop-profile.md)  
4. Else tenant default TaxProfile (`is_default=true`)  
5. Else `5.00` fallback (legacy safety)

A `composition` shop collects no tax at all (Bill of Supply). Line `tax_rate` is still stored, but all GST amounts are 0.

## MenuItem

```
tax_profile_id: UUID | null   # null → tenant default
```

## Seed (trial provision)

| code   | name    | rate | default |
|--------|---------|------|---------|
| gst_0  | GST 0%  | 0    | no      |
| gst_5  | GST 5%  | 5    | **yes** |
| gst_12 | GST 12% | 12   | no      |
| gst_18 | GST 18% | 18   | no      |

## API

- `GET  /api/v1/tax-profiles/` — list (active by default; `?all=1` includes inactive)
- `POST /api/v1/tax-profiles/` — create `{ code, name, rate_percent, split_halves? }`
- `PATCH /api/v1/tax-profiles/<id>/` — update name/rate/active/split
- `POST /api/v1/tax-profiles/<id>/default/` — set as tenant default

Catalog item create/update accept `tax_profile_id` (null clears override).

## Billing / receipt

- Line stores resolved `tax_rate` snapshot
- GST is computed **per line** on its taxable value after the bill discount and service charge are allocated: CGST = SGST = rate/2, or IGST = rate when inter-state. See billing.md § Tax maths. There is no blended or weighted invoice rate any more.
- Receipt shows a **per-rate GST summary** (rate, taxable, CGST, SGST / IGST), round-off and grand total (receipt.md)
- `split_halves` is legacy. The CGST/SGST vs IGST split now depends on the place of supply, not on the profile.

## Out of this slice

- Per-line tax picker on POS
- E-invoice (IRP), cess
- Tax-inclusive menu prices
