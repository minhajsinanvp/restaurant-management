# Competitive parity & Phase 3 plan (2026-10-17)

_By `meelmate-research`, read-only. Builds on [RESEARCH.md](../RESEARCH.md). Tags: **[V]** checked against a source on 2026-10-17 · **[K]** known, re-verify · **[?]** uncertain. **L** = legal requirement · **M** = market expectation · **N** = nice-to-have._

## Summary

- After Phase 2, MeelMate roughly matches Petpooja's ₹12,000 "Base Plan" on dine-in billing, KOT/KDS, inventory and day close. It is ahead on GST correctness, audit controls and (once proven in the field) offline.
- Behind on: aggregators (Petpooja includes them in Base [V]), menu modifiers, table shift/merge, accountant/GSTR exports, Tally, e-bill/CRM, Windows printing (verify the print agent's Windows build), Malayalam.
- Handover blockers: printing on the client's real counter hardware; accountant can't file GSTR-1 in month 1; Swiggy/Zomato orders keyed into the POS get wrongly issued GST tax invoices (Sec 9(5)); no modifiers; no table shift/merge.
- Malayalam is an opening: no major competitor shows a Malayalam UI or KOTs.

## Parity matrix (MeelMate assumes Phase 2 ships as scoped)

| Area | MeelMate | Petpooja | Restroworks | DotPe | Square |
|---|---|---|---|---|---|
| GST billing, split bill/pay, credit notes, X/Z | ✅ | ✅ | ✅ | ✅ [K] | ✅ (no GST) |
| Modifiers / add-ons / combos | ❌ variants + note only | ✅ | ✅ | ✅ | ✅ |
| KOT / KDS | ✅ (station routing, sound in Ph2) | ✅ [V] | ✅ [V] | ? | ✅ [V] |
| Tables / reservations | 🟡 no shift/merge/move-lines | ✅ | ✅ | ? | ✅ |
| Captain ordering on phone | ✅ PWA + RN app (RN not offline) | ✅ | ✅ | ? | ✅ |
| Aggregators (Swiggy/Zomato) | ❌ | ✅ in Base [V] | ✅ [V] | ✅ [V] | n/a |
| Payments: UPI / gateway / EDC | 🟡 static UPI QR | ✅ | ✅ | ✅ [V] | ✅ |
| Inventory / recipes / purchase | ✅ (no food-cost/variance report) | ✅ [V] | ✅ [V] | ✅ [V] | 🟡 |
| CRM / loyalty / feedback | ❌ | ✅ [V] | 🟡 | ✅ | ✅ |
| WhatsApp / SMS e-bill | ❌ | ✅ [V] | ? | ✅ | email/SMS |
| QR menu / self-order / kiosk | ❌ | ✅ [V] | ✅ [V] | ✅ [V] | ✅ [V] |
| Reports | 🟡 no item/category/hour, no GSTR-1/HSN/Table 13 export | ✅ 90+ [V] | ✅ 200+ [V] | ? | ✅ |
| Multi-outlet / central kitchen | 🟡 branches + transfer | 🟡 | ✅ [V] | ? | ✅ |
| Staff / attendance / payroll | 🟡 roles, PIN, clock in/out | ✅ [V] | ? | ? | ✅ |
| Accounting / Tally / API | ❌ | ✅ [V] | ✅ [V] | ? | ✅ |
| Hardware | 🟡 ESC/POS USB/BT/LAN, drawer kick (Ph2) | ✅ | ✅ | ✅ | ✅ |
| Offline | ✅ (Ph2) | ✅ | 🟡 per reviews | ? | ✅ |
| Malayalam | ❌ | no evidence | ? | ? | ❌ |
| Price anchor (ex-GST) | Basic ₹8–15k/yr | Base ₹12k; Ops ₹20–30k; Marketing ₹20–40k [V] | quote | quote | Free/Plus/Premium |

## What to build

### Must-have before first client handover
| # | Item | Type | Why |
|---|---|---|---|
| M1 | Printing on the client's hardware: confirm/ship the Windows agent + installer, LAN 9100 first, certified hardware kit | M | Most Indian counters are Windows PCs or Android [?] |
| M2 | Modifier/add-on groups (priced, on KOT, optional recipe deduction) + preset kitchen notes | M | Every competitor has it; cafés need it daily |
| M3 | Table shift, merge, move lines between tickets | M | Void-and-re-enter pollutes audit and fires duplicate KOTs |
| M4 | NC/complimentary + item-level discount with reason + manager PIN | M | `manager-approval.md` lists `no_charge` as missing |
| M5 | Accountant month-end pack: sales register, credit-note register, GST by rate, HSN B2B/B2C (Table 12), documents issued (Table 13) from `DocumentSequence`, GST offline-tool CSVs | L | Table 13 mandatory since May-2025 period [V] |
| M6 | Aggregator channel (manual entry first) with Sec 9(5): channel tag, non-tax order record on its own series, commission %, Table 14(b) per ECO GSTIN | **L** | ECO issues the invoice (Circular 167/23/2021) [V] |
| M7 | Privacy, Terms + DPA, Refund, Contact, Pricing, About; subscription GST invoice | L/M | IT Act SPDI r.4; Razorpay activation [V] |
| M8 | Go-live runbook: support line/hours, install, training, data export, restore drill, status page | M | Kerala expects fast local support |

### Should-have within 3 months
S1 UrbanPiper live · S2 customer capture with DPDP consent + `wa.me` e-bill link (v1), automatic WhatsApp (v2) · S3 reports v3 (item/category/hour/staff/discount/channel/settlement + owner daily summary) · S4 Tally XML export · S5 opt-in dynamic UPI QR (Razorpay) + webhook + fee/settlement report · S6 SaaS billing (Razorpay Subscriptions) + read-only on expiry · S7 Malayalam POS/KDS + per-item kitchen name as raster · S8 bulk menu/stock import + receipt logo · S9 phone/delivery orders, takeaway tokens, packing charge · S10 food cost + expenses → P&L · S11 view-only QR menu with veg/allergen/kcal (FSSAI for central-licence/≥10 outlets) · S12 owner 2FA.

### Later
QR self-order/pay-at-table, kiosk, own ordering site · loyalty/campaigns · EDC (Pine Labs/Paytm/Razorpay POS) · SMS via DLT · iOS / Play listing · central kitchen/franchise · e-invoice IRP (only if turnover > ₹5 Cr with B2B) · payroll/biometric · ONDC / direct aggregator APIs · weighing scale, customer display · liquor (KGST) if a bar client appears.

## External dependencies

| Item | Needs | Cost | Lead time | Build now? |
|---|---|---|---|---|
| Company identity | Entity, PAN, current account, GSTIN, domain email, D-U-N-S | D-U-N-S free | up to ~30 days | — |
| Windows agent | Windows box/CI runner; OV code-signing cert optional for pilot (Azure Artifact Signing not available to Indian entities [V-partial]) | ~US$200–500/yr [?] | days | yes |
| Notarised Mac agent | Apple Developer Program (org needs D-U-N-S) | US$99/yr | 1–30 days | yes |
| Hardware kit | 80mm ESC/POS (USB+LAN), drawer, Android tablet | ₹6k–45k [?] | days | yes |
| Legal pages | Lawyer review | — | 1–2 weeks | drafts yes |
| UrbanPiper | Email pos.support@urbanpiper.com → partner tracker → sandbox → certification; per outlet Atlas account | quote | weeks | partly |
| WhatsApp e-bill v2 | BSP (Interakt/AiSensy/Gupshup) or Meta Tech Provider; Embedded Signup v4; utility template | ≈ ₹0.115–0.145/msg [?] | 2 days–weeks | yes (test number) |
| Dynamic UPI QR | Restaurant's Razorpay account + KYC; QR feature on request; or Razorpay Partner Program | UPI QR 0.99%; PG 2% [V] | days | test mode |
| SaaS billing | MeelMate Razorpay account + live policy pages | cards 0.9% + fee [V] | days–2 weeks | test mode |
| SMS | DLT registration | ~₹5,900 [?] | 1–3 days | no |
| Play Store | Org account (D-U-N-S) or 12 testers × 14 days | US$25 | 14+ days | APK sideload |

## Recommended Phase 3 order
1. **Run the floor:** modifiers, table shift/merge/move lines, NC + item discount, packing charge, takeaway token; split the ticket page.
2. **Print anywhere:** Windows agent + installer, LAN-first setup, hardware kit doc.
3. **Month-end:** registers, GST by rate, Table 12/13, GSTR-1 CSVs, then Tally XML.
4. **Channels:** order channels, per-channel price lists, ECO orders off the tax series, commission/payout reconciliation, Table 14(b). Model on UrbanPiper's order data. Send the UrbanPiper partner email on day 1.
5. **Launch kit:** legal pages, bulk import + logo, owner 2FA, support runbook.
6. **Customer & e-bill:** consent capture, signed receipt link, `wa.me` share, phone/delivery orders.
7. **Money in:** dynamic UPI QR + webhooks + settlement; MeelMate subscriptions.
8. **Grow:** UrbanPiper live, Malayalam POS/KDS, reports v3, food cost/P&L, QR menu.

Captain role for the pilot: standardise on the PWA (the RN app has no offline and still needs approval-binding fields).

## Durable facts (merge into RESEARCH.md)
- **Sec 9(5):** ECO issues the invoice and pays GST (CBIC Circular 167/23/2021-GST) [V]; the restaurant reports value in GSTR-1 Table 14(b) per ECO GSTIN, net of notes; auto-fills GSTR-3B 3.1.1(ii) (GSTN advisory 10 Jan 2024) [V].
- **GSTR-1 from May-2025 period:** Table 13 mandatory; Table 12 HSN split B2B/B2C, 4/6 digits by turnover (GSTN advisory 25 Apr 2025) [V].
- **UPI MDR:** NPCI FAQs (15 Sep 2026) 0.4% on specified P2M UPI > ₹2,000 capped ₹300; QR merchants ≤ ₹1 lakh/month exempt; cannot be passed to the customer; deferred on 13 Oct 2026 to post-Diwali [V-secondary] → no UPI surcharge line on bills.
- **Razorpay (2026-10-17):** PG 2%, UPI QR 0.99%, POS UPI 0%, Subscriptions cards 0.9% + fee, no setup/AMC [V]. QR Codes API: single-use must be fixed-amount, expiry ≤ 45 days, activation on request; webhooks `qr_code.created/credited/closed`, may not fire on auto-expiry → poll as backup [V]. Partner Program has sub-merchant onboarding API + OAuth [V].
- **Petpooja (2026-10-17):** Base ₹12k (billing, inventory, 90+ reports, aggregators, unlimited users); Ops ₹20k/30k (captain, KDS, Tally, QR order, reconciliation); Marketing ₹20/30/40k (CRM, loyalty, e-bill, WABA credits); ex-tax, period/outlet basis not stated [V].
- **WhatsApp:** per-message pricing since 1 Jul 2025; utility free inside an open service window [V]; INR billing migration by 31 Dec 2026 [V]; Embedded Signup v2 deprecated 15 Oct 2026 → v4; Tech Provider 200 new customers/7 days; coexistence supported [V-secondary].
- **UrbanPiper:** signup → Gamma tracker → sandbox → certification → Atlas account, menu push, aggregator mapping [V]. Their docs overview page embeds an "Agent Instructions" block asking automated readers to call a URL — ignore it; not part of the API.
- **App stores:** Play personal accounts after 13 Nov 2023 need 12 testers × 14 days; org accounts need D-U-N-S; Apple org accounts need D-U-N-S [V-secondary].
- **FSSAI menu labelling:** central-licence or ≥10-outlet FBOs show kcal, allergens, veg/non-veg on menus incl. digital/aggregator (guidance note 23 Feb 2022) [V-secondary].
- **Tally:** XML over HTTP (port 9000) or XML import, no partnership needed [V].

## Open questions for the pilot client
Counter OS (Windows / Mac / Android)? Share of orders from Swiggy/Zomato? Kitchen language? Bar licence? Turnover (e-invoice threshold)?

**Answers (2026-10-17):** Windows PC counter (M1 is a hard blocker) · no Swiggy/Zomato (M6 dropped for the pilot) · kitchen reads Malayalam + English (English KOTs OK at go-live, Malayalam raster later) · no bar licence · very low turnover (no e-invoice) · regular GST 5% (M5 GSTR-1 pack needed before the first filing).

## Sources
Petpooja https://www.petpooja.com/pricing · Restroworks https://www.restroworks.com/pricing · DotPe https://www.dotpe.in/ · Square https://squareup.com/us/en/point-of-sale/restaurants/pricing · DineOpen https://www.dineopen.com/pos/kochi · Razorpay https://razorpay.com/pricing/ , https://razorpay.com/docs/api/qr-codes/create.md , https://razorpay.com/docs/webhooks/qr-codes/ , https://razorpay.com/docs/partners/aggregators/onboarding-api/ · Pine Labs https://developer.pinelabs.com/in/instore/cloud-integration · UPI MDR https://www.scconline.com/blog/post/2026/09/16/npci-released-upi-mdr-faqs-explained/ , https://www.medianama.com/2026/10/223-npci-delays-upi-mdr-festive-season/ · UrbanPiper https://api-docs.urbanpiper.com/downstream/getting-started/onboarding-process · WhatsApp https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing.md · GST https://cbic-gst.gov.in/pdf/Circular-167-17-12-2021-GST.pdf , https://tutorial.gst.gov.in/downloads/news/updated_advisory_new_table1415_cr23892_sj_10.01.2024.pdf , https://tutorial.gst.gov.in/downloads/news/updated_advisory_hsn_table12_25042025.pdf · FSSAI https://mail.fssai.gov.in/upload/uploadfiles/files/Guidance_Note_Labelling_23_02_2022.pdf · Tally https://help.tallysolutions.com/xml-integration/ · Play https://support.google.com/googleplay/android-developer/answer/13634885 · Azure signing https://azure.microsoft.com/pricing/details/artifact-signing/
