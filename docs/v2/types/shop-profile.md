# Shop legal profile (bill header) — MeelMate ERP V2

Legal details printed on every bill (GST Rule 46 + FSSAI). The shop (Tenant) holds them; a Branch may override some of them.

Code: `backend/apps/core/shop_profile.py` (services), `backend/apps/core/gst.py` (state table + validators).
UI: Admin → Settings → **Shop profile** (`/admin/shop-profile`); branch overrides on Admin → Branches → "Bill details".

## Tenant fields

```
legal_name: string        # as on the GST certificate; bill falls back to tenant.name
gstin: string             # 15 chars, validated (format + state + mod-36 check digit)
fssai_license: string     # exactly 14 digits
tax_regime: "regular" | "specified_premises" | "composition" | "unregistered"
state_code: string        # GST state code, e.g. "32" Kerala; derived from GSTIN when blank
address_line1 / address_line2 / city / pincode (6 digits) / phone
bill_footer: string       # ≤ 500 chars; "" = no message (bills end at the total, receipt.md § Compact bill)
upi_vpa: string           # e.g. shop@okaxis — enables the UPI QR on open bills
upi_payee_name: string
```

Regimes:
- `regular`: restaurant GST 5% (2.5% CGST + 2.5% SGST), no ITC. Tax Invoice.
- `specified_premises`: 18% with ITC. Items with no tax profile default to 18%. Tax Invoice.
- `composition`: no GST is collected or shown. A **Bill of Supply** with the legend "Composition taxable person, not eligible to collect tax on supplies".
- `unregistered` (since 2026-10-19): not GST registered (turnover under the registration limit: ₹20 lakh for restaurant service in most states, ₹10 lakh in special-category states). No GST is collected or shown (CGST Act s.32: an unregistered person must not collect tax). Titled **BILL**, no GSTIN, no legend. Internally `document_type = bill_of_supply` (so agents ≤ 0.7 and the RN app hide GST rows) and numbers come from the `BS` series; `Invoice.supplier_snapshot.tax_regime` tells it apart from composition.
  - Rule: an unregistered shop has **no GSTIN anywhere**. `PATCH /tenant/settings/` → 400 `details.gstin` when the regime is (or becomes) `unregistered` and the shop GSTIN is not blank (clear it in the same save), and 400 `details.tax_regime` while any branch has its own GSTIN; branch create/PATCH with a GSTIN → 400 `details.gstin`. `resolve_supplier` blanks the GSTIN as a backstop.
  - `missing` does not list `gstin` for an unregistered shop.
  - `Tenant.NO_TAX_REGIMES = (composition, unregistered)`: use it for every "does this bill collect GST?" check.
  - Why this is safe for MeelMate to offer: the regime is a statement of the shop's legal status, not a per-bill switch. It applies to new and open bills only, closed bills keep their snapshot, and every change is audited (`tenant.legal_profile.update`). A GST-registered shop that picks it is the one breaking the law, and the GSTIN rule makes that a deliberate act rather than a slip.

**Tax (GST) switch off** (plan-modules.md, 2026-10-29): whatever the regime, a new or open bill
collects no GST: `document_type = bill_of_supply`, tax 0, `BS` number series, receipt titled
BILL OF SUPPLY with no GST rows (the `unregistered` path in `billing.legal.tax_context`). Closed
bills never change. Turning the switch off is blocked while the shop has a GSTIN on `regular` /
`specified_premises`, or has open bills.

## Branch overrides (blank = use the shop's value)

```
Branch { gstin, fssai_license, state_code, phone, address }
```
The branch address (multi-line text) replaces the shop's address lines. A branch in another state should have its own GSTIN.

## Effective supplier

`resolve_supplier(tenant, branch) → { legal_name, trade_name, branch_name, gstin, fssai_license, address_lines[], state_code, state_name, phone, tax_regime, bill_footer, currency_code, timezone }`

Branch values win over the shop's. When an invoice closes, this dict is frozen in `Invoice.supplier_snapshot`. Receipts for closed bills render from the snapshot only.

## API

`GET /api/v1/tenant/settings/` (any staff member):
```
{ waiters_can_bill, packing_charge_enabled, prices_include_tax,
  manager_pin_required, name, legal_name, gstin, fssai_license, tax_regime, state_code, state_name,
  address_line1, address_line2, city, pincode, phone, bill_footer, upi_vpa, upi_payee_name,
  currency_code, timezone, day_end_hour,   # business-day.md (0..8, default 5)
  missing: string[],            # legal fields a valid INR bill still needs (legal_name, gstin, fssai_license, state_code, address_line1)
  options: { tax_regimes: [{value, label, help}], states: [{code, name}] } }
```

`PATCH /api/v1/tenant/settings/` (owner/manager, `Cap.SHOP_SETTINGS_WRITE`):
- Body: any subset of the profile fields and/or `waiters_can_bill`, `packing_charge_enabled` (packing-charge.md), `prices_include_tax` (tax-profile.md § Tax-inclusive prices; new bills only), `tokens_enabled`, `token_max` (takeaway-tokens.md), `day_end_hour` (business-day.md: 0..8).
- Returns the same shape as GET.
- 400 `validation_error` with `error.details = { field: message }`, e.g. `{ "gstin": "GSTIN check digit does not match…" }`.
- The GSTIN's first two digits must equal `state_code`.
- Module switches (plan-modules.md § Server gating map): a field whose screen is switched off →
  403 `feature_disabled` for that switch, nothing saved. Shop-profile fields → `settings.shop_profile`;
  `waiters_can_bill` → `core.staff`. GET stays open.
- `paid_bill_print` is **superadmin only** since 2026-10-29 (quick-bill.md § Printing when a bill
  is paid): a PATCH that sends it → 403 `managed_by_support`, nothing saved; GET leaves it out.
- `manager_pin_required` is **superadmin only** since 2026-10-30 (manager-approval.md § Shop
  setting, `ops/tenants/<id>/manager-pin/`): a PATCH with it or the old `manager_pin_skip` → 403
  `managed_by_support` "Manager PIN is set by MeelMate support.", nothing saved. GET still returns
  it (read-only, the POS shows the PIN box from it); `manager_pin_skip` and
  `options.manager_pin_actions` are gone.
- Changes are audited as `tenant.legal_profile.update` with from/to values.

`PATCH /api/v1/branches/<id>/` and `POST /api/v1/branches/` also accept `gstin, fssai_license, state_code, phone` (plus the existing `address`). They are validated the same way, and `BranchSerializer` returns them.

## Onboarding

The setup checklist has a required step `shop_profile` ("Add GSTIN, FSSAI & address for bills", link `/shop-profile`) for INR shops. It is done when `missing` is empty.

## Timezone & currency on the web client

`GET /api/v1/tenant/me/` returns `slug`, `timezone` (IANA, default `Asia/Kolkata`) and `currency_code` (ISO 4217, default `INR`). The web client caches them in `localStorage["meelmate.tenant_locale"]` (`web/src/lib/tenantLocale.ts`) on every POS/KDS/admin login and on each `/tenant/me/` load. Until that happens it uses the device timezone and INR.

- **Dates sent to the API.** `from`/`to` query params are calendar dates in the shop's timezone (the backend runs `datetime.combine(d, time.min, tzinfo=tenant_tz)`). Build them with `todayYmd()` / `addDaysYmd()` from `lib/datetime.ts`, never `toISOString().slice(0, 10)`, which gives a UTC date (a day behind from 00:00 to 05:30 IST).
- **Dates displayed.** `formatDateTime` / `formatTime` render in the shop's timezone unless the caller passes `timeZone`. `formatBusinessDate` takes a plain `YYYY-MM-DD` and never shifts it.
- **Money displayed.** `formatCurrency(amount, currency_code)` and `currencySymbol(code)` from `lib/money.ts`. Prefer the object's own `currency_code`, then `tenantCurrency()`. Never write a literal `₹`.
