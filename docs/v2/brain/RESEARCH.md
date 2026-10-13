# MeelMate — Market & Compliance Research (living)

_Last updated: 2026-10-13 by `meelmate-research` agent. Confidence: **[V]** source-checked · **[K]** known, re-verify · **[?]** uncertain._

## 1. Competitors (India + global reference)

| Vendor | Position | Notable | Small-outlet price |
|---|---|---|---|
| Petpooja | SMB leader (India) | Billing, recipes, KDS, captain app, 200+ integrations (Zomato/Swiggy, Tally), CRM | ~₹10k yr-1 / ₹7.5k renewal via resellers [V]; official USD $800+/yr |
| Restroworks (Posist) | Chains/enterprise | Central kitchen, franchise, analytics, APIs | Quote; ~₹2–5k+/outlet/mo [?] |
| DotPe | QR ordering + payments | QR dine-in, WhatsApp commerce, Rista POS | Quote |
| UrbanPiper | Aggregator middleware | Swiggy/Zomato/ONDC → POS, menu sync, ~48h go-live [V] | Per outlet/mo, quote |
| Toast / Square | Global reference | Handhelds, KDS, offline, payroll | $0–69/mo + processing [K] |

**Table stakes (India 2026):** GST billing (CGST/SGST, SAC), KOT printing, tables, Zomato/Swiggy sync, UPI QR, recipe inventory, day-end reports, captain app, offline billing, thermal printers, Tally export, WhatsApp/SMS e-bill.
**Differentiators for MeelMate:** truly reliable offline, KDS timers, waste tracking, central kitchen/transfers, owner mobile analytics, QR self-order, **Malayalam UI**, fast local support.
**Pilot price anchor:** Basic ₹8–15k/yr/outlet · Standard ₹1–2k/mo · Enterprise quote.

## 2. India legal must-haves

### GST tax invoice (Rule 46 CGST Rules) [K]
Supplier name/address/GSTIN · consecutive serial ≤16 chars unique per FY · date · recipient GSTIN if B2B (name/address/place of supply if unregistered & ≥ ₹50k) · **SAC 996331** · description, qty, unit · taxable value net of discount · CGST+SGST (or IGST) rate & amount · place of supply (inter-state) · reverse charge flag · signature.
→ Series **per GSTIN × FY × series**, auto-reset 1 April, **gapless**, voids stay in sequence.

### Rates [V]
- **5% no ITC** — standalone restaurants and hotel restaurants not in "specified premises".
- **18% with ITC** — "specified premises" (hotel room value > ₹7,500/day in previous FY, or opted in). Per property per FY.
- GST 2.0 (22 Sep 2025) changed hotel rooms ≤ ₹7,500 to 5%; **restaurant rates unchanged**.
- **Aggregator orders (Sec 9(5))** — Zomato/Swiggy pay the 5%; POS must tag as "tax paid by ECO" and not double-count.
- **Composition scheme** — issue a **Bill of Supply**, no tax shown, legend "composition taxable person, not eligible to collect tax on supplies". Needs a per-tenant tax-regime switch.

### E-invoicing [V]
Only **B2B** invoices for PAN turnover > ₹5 Cr. B2C dine-in is out of scope. AATO ≥ ₹10 Cr → report to the IRP within 30 days. Enterprise-only (IRP/GSP integration).

### Service charge [V]
CCPA guidelines (Jul 2022) were upheld by Delhi HC on 28 Mar 2025; an appeal is pending, with no final Division Bench ruling found. → **Off by default, removable per bill, labelled voluntary, removal audited.**

### FSSAI [V]
The 14-digit licence number is mandatory on every bill since 1 Jan 2022. → Required outlet field, printed on every receipt.

### Other [K]
- Round to the nearest rupee with a "Round off" line.
- **Credit notes (Sec 34):** a separate series referencing the original. Never edit a final bill.
- **Retention (Sec 36):** 72 months from the annual-return due date (~8 yrs). Offer an export before account deletion.
- **Legal Metrology:** dine-in may exceed MRP, but OTC sale of packaged goods may not. Support an MRP field and a retail flag.
- **Kerala:** the Flood Cess ended 31 Jul 2021 [V]. Keep a generic cess engine.

### DPDP Act 2023 + Rules 2025 [V]
- Rules notified 13 Nov 2025. Consent-manager provisions ~Nov 2026. Notice, consent, rights, breach notification and erasure enforceable from **~13 May 2027**.
- MeelMate = **Data Processor** for diner data (the restaurant is the Fiduciary), and Fiduciary for owner/staff accounts.
- Build:
  - DPA in the ToS.
  - Consent checkbox + notice for marketing phone capture (an e-bill alone counts as legitimate use).
  - Opt-out/erasure.
  - Breach runbook.
  - Retention limits, with marketing profiles kept separate from invoices.
  - Explicit consent for biometrics.

## 3. Payments
- **UPI QR:** start with a static/intent QR (`upi://pay?pa=&am=&tr=<billId>`). Move to a payment-provider dynamic QR (Razorpay/PhonePe/Paytm) with webhooks for automatic confirmation.
- **EDC:** Razorpay POS (Ezetap), Pine Labs Plutus — push amount to terminal.
- **Reconciliation:** payment intent per bill. Webhook match on `tr`. Day-close settlement vs POS tenders.
- **PCI:** never store a PAN. Keep only provider refs and the last 4 digits.

## 4. Aggregators
- **Direct Swiggy/Zomato partner APIs:** gated, need certification.
- **Fastest route:** UrbanPiper middleware, one connector.
- **ONDC:** ~3% share, fading. Later, via a seller app (Magicpin).
- **Must-haves:** auto-accept + auto KOT, Sec 9(5) tagging, commission tracking, per-channel pricing.

## 5. Operational expectations [K]
- **KOT:**
  - One KOT per station.
  - Add-on prints as "ADD-ON".
  - Cancelled items print a "CANCEL KOT" and need a reason.
  - KOT numbers are separate from bill numbers.
  - Table transfer, merge, split.
- **Day close:**
  - Opening float.
  - Blind cash count + variance.
  - X-report (mid-day) / Z-report (end of day, locks the day).
  - Day close blocked while bills are open.
  - **Business date ≠ calendar date.**
- **Controls:** manager PIN/OTP for void, post-bill discount, refund, reprint ("DUPLICATE"), price override, NC/complimentary. Reason codes + immutable audit.
- **Printing:**
  - ESC/POS over LAN 9100, USB and BT.
  - 58mm (32/42 cols) / 80mm (42/48 cols).
  - Category → station routing + fallback printer.
  - Cash drawer kick.
  - Malayalam as raster.
- **Offline:** full billing loop locally. Device-prefixed or pre-allocated invoice numbers. KOT over LAN.
- **Support:** WhatsApp/phone 9am–midnight. On-site setup in the pilot city. SLA 99.5–99.9%.

## 6. SaaS credibility
- **Security baseline:**
  - OWASP ASVS L1 (L2 for auth/tenancy).
  - TLS 1.2+, HSTS.
  - Argon2/bcrypt.
  - Owner 2FA.
  - Staff PIN per device.
  - Rate limits.
  - Append-only audit (actor, IP, device, before/after).
- **Backups:** encrypted, tested restore. RPO ≤ 15 min, RTO ≤ 4h. India-region hosting. Status page.
- **Razorpay-required site pages [V]:** About, Contact (legal name, address, phone, email), Pricing, Terms, Privacy, Cancellation & Refund (with timelines), Shipping ("N/A — digital"). Plus a Grievance Officer.
- **Accessibility:** WCAG 2.1 AA for admin + marketing. i18n from day one.

## 7. Open items to verify
- Status of the Delhi HC Division Bench appeal.
- Real competitor quotes.
- Swiggy/Zomato partner API terms.
- Exact Rule 46 / Sec 34 / Sec 36 text on cbic-gst.gov.in.
- Kerala Shops & Establishments staff record rules.
