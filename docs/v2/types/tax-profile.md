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
3. Else tenant default TaxProfile (`is_default=true`)  
4. Else `5.00` fallback (legacy safety)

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

- Line stores resolved `tax_rate` snapshot (unchanged)
- Invoice recalculate still uses weighted line rates (works with mixed slabs)
- Receipt / open-bill close: **Taxable value**, **GST total @ X%**, **SGST (X/2%)**, **CGST (X/2%)**, **Net total** (India cafe standard)

## Out of this slice

- Per-line tax picker on POS
- Interstate IGST, HSN codes, e-invoice
- Tax-inclusive menu prices
