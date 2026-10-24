# Small-shop audit (2026-10-23): owner walkthrough + Kerala small-shop market

_Two parts:_
- _An owner's walkthrough of the app: the Nut.Mug guide screenshots in `docs/v2/client/nutmug/guide/shots/` plus code checks._
- _A `meelmate-research` pass on what small Kerala food shops use and need._

_Builds on [RESEARCH.md](../RESEARCH.md) and [COMPETITIVE_2026-10-17.md](COMPETITIVE_2026-10-17.md), which covered full restaurants and Petpooja._

**Tags:** **[V]** checked against the source on 2026-10-23 · **[V-sec]** seen only via a secondary source or search summary · **[?]** uncertain.
**Types:** **L** = legal · **M** = market expectation · **N** = nice to have.

**Target shops:** tea shops, cool bars, juice and shake shops, bakeries with a counter, small meals and biriyani "hotels", thattukada-style evening snack spots, and small cafés like Nut.Mug.

## Summary

1. **Petpooja is not the competition for a small Kerala shop.** The real rivals:
   - Free or cheap phone apps: Vyapar free / ~₹3.4k a year, myBillBook ₹399 a year, Swipe free.
   - Free POS: Loyverse, and the new **Zoho POS for Restaurants, free up to ₹12 lakh of invoices a year** [V].
   - Kerala's MealNix, which has a free Starter plan [V].
   - OkCredit, a free credit ledger in Malayalam [V].
   - Dealer bundles: an Android handheld + 58mm printer + 1-year licence for about ₹10.5k [V].
2. **The cheap apps have no kitchen flow.**
   - myBillBook: "does not currently support KOT/KDS" [V].
   - Petpooja Lite: has KOT, but can't bill offline [V].
   - **MeelMate's opening:** KOT, tokens, offline billing and correct GST, at close to phone-app prices.
3. **Billing is too slow for a counter.** One tea today takes about 7 taps over 3 screens (§2.1). Small shops judge software by billing speed at rush hour.
4. **Small-shop basics are missing:**
   - Credit ("pattu") ledger for regulars.
   - Daily expenses and today's profit.
   - WhatsApp bill.
   - UPI tally at day close.
   - Item-wise, category-wise and hour-wise reports.
5. **One legal bug.** A shop on Regular GST with no GSTIN still prints **TAX INVOICE** and charges 5% GST (§2.2).
6. **Price.** RESEARCH.md anchors Basic at ₹8–15k a year. That is the Petpooja band and 3–4× what small shops pay today. Proposal: a **Counter plan at about ₹2,999 a year** (§5).

## 1. What already beats the cheap apps (sell these)

- **Takeaway tokens** in the base product. Petpooja sells them only in its ₹20k Ops add-on [V].
- **KOT, kitchen notes and kitchen screen.** myBillBook has no KOT [V]; Vyapar's restaurant page doesn't mention it.
- **Offline billing with KOT.** Petpooja Lite needs internet [V]. Loyverse loses unsynced receipts on sign-out [V].
- **Bills can't be edited or deleted; numbering has no gaps; credit notes for refunds.** A trust point: owners complain that cheap apps get totals wrong [V-sec].
- **All three bill types:** GST, composition (Bill of Supply) and "Not GST registered".
- **Day close** with blind cash count and note-by-note counting.
- **Live printer status** in POS and Admin.
- **Item "Not available" switch**, one by one or in bulk.
- **Waiter-wise sales.**
- **Packing charge** on parcel orders.

## 2. Owner walkthrough: problems found

### 2.1 Counter billing speed (M, highest impact)

**One tea, cash, today:**
1. Floor → **New takeaway**.
2. Tap **Tea**. A sheet opens: [`onTapAdd`](../../../../web/src/app/pos/ticket/[orderId]/page.tsx) opens it on *every* tile tap.
3. **Add**.
4. **Bill all unbilled**.
5. **Pay due · close**.
6. Receipt screen.
7. **Floor**.

That is about 7 taps over 3 screens, plus **Send kitchen** when KOTs are on.

**Suggestions:**
- **Quick bill (counter mode).**
  - A tile tap adds 1 straight away. Long-press opens qty, size and note.
  - Big **Cash ₹230** / **UPI ₹230** buttons bill, close and print in one tap, then start the next takeaway on the same screen.
  - Target: 2–3 taps for a single-item sale.
- **Cash tendered keypad** (₹500 → return ₹270). Nothing like this exists in the POS.
- **POS opens on the counter screen when Tables is off.** Already open in BRAIN §5 "Module switches".
- **Favourites / top sellers first** on "All". Today "All" is not ordered by sales.
- **Item short codes** for keyboard billing on Windows counters such as Nut.Mug's.
- **Clear the floor top bar for small shops.** It has 10 buttons: Shop picker (with one shop), Clock in, New takeaway, Refresh, Admin, Day, Bills, Account, Sign out, Shortcuts.
- **Hide seat chips** (No seat / Seat A–D) unless the shop turns them on.
- **Category rail:** use full names. Today it shows letter blocks with cut names ("DOSA &", "MANDHI &").
- **Plain words.**
  - "Check items (or Bill seat), then open bill. Nothing auto-selected."
  - "Fire new (0)".
  - "Apply pricing".
  - Two pay buttons, "Add upi pay" and "Pay due · close".
  - An owner or new cashier won't follow these. Malayalam later (§4).

### 2.2 Bill and receipt

- **L: TAX INVOICE without a GSTIN.**
  - [`missing_profile_fields`](../../../../backend/apps/core/shop_profile.py) only *lists* a missing GSTIN; billing goes ahead.
  - [`receipt.py`](../../../../backend/apps/billing/receipt.py) then titles the bill TAX INVOICE and adds CGST/SGST.
  - The Nut.Mug guide receipt (`shots/receipt.jpg`) shows exactly this: TAX INVOICE, 5% GST, no GSTIN, no FSSAI line.
  - A person who isn't registered may not collect GST.
  - **Fix:** refuse to close a GST bill in the Regular or Specified regime until a GSTIN is saved, with a clear message pointing to Shop profile or "Not GST registered".
- **L: FSSAI.**
  - The rule asks for the "14-digit FSSAI License **or Registration** number" on bills [V-sec]. Basic registration covers turnover up to ₹12L, which is most small shops.
  - `receipt.py` prints "FSSAI Lic. No." → change it to "FSSAI Lic./Reg. No.".
  - Also nudge hard when the number is empty: it's required on every bill.
- **80mm web receipt layout.** Column headers wrap ("Qt / y", "Amoun / t") and amounts break ("160.0 / 0") in `shots/receipt.jpg`.
- **Paper.** "SAC 996331 · GST 5%" prints under every line. Print it once in the tax summary when every line shares it; this matters on 58mm rolls.
- **Small-shop extras:**
  - Shop logo (BRAIN Phase 3 #5).
  - Instagram handle / Google review QR in the footer.
  - **WhatsApp bill:** a `wa.me` link to a signed receipt URL (Phase 3 #6). None exists today.

### 2.3 Owner's view (Dashboard, Reports)

- **Reports are totals only.**
  - [`build_day_report`](../../../../backend/apps/reporting/services.py) returns totals plus `top_items[:10]`.
  - Missing: a full **item-wise** list, **category-wise**, **hour-wise** (when to staff up), and a **month summary** with day-by-day rows.
- **No expenses, no profit.** The owner can't see "sales − gas, milk, vegetables, wages = what I made today". This is SOFTWARE_FIRST item 5, not built.
- **No customer credit ledger.** No code exists for it.
- **Dashboard:**
  - Qty shows as "6.000"; whole items should show "6".
  - The "Tips today" card means little to Kerala small shops; hide it when it's zero.
  - Add a **phone-first** owner view and a **nightly WhatsApp summary** (sales, cash, UPI, expenses, profit, top items).
- **Day close:** the cash count has a ₹2,000 row, a note the RBI withdrew in 2023. Drop it, or put it last.

### 2.4 Menu admin

- **Item form gaps:**
  - No veg / non-veg switch. `MenuItem.is_veg` exists and the public menu shows it, but the Admin form can't set it.
  - No short code, Malayalam name, MRP, or "goods vs restaurant service" choice (§4).
- **Speed for 75+ items.** Big cards force a lot of scrolling. Add:
  - A **list view with inline price edit**.
  - **Bulk price change** (e.g. +₹5 on all juices).
  - **Excel import** (Phase 3 #5).

## 3. Small-shop competitors (cheapest tier a single outlet would buy, ex-GST)

| Vendor | Price | Device / offline | KOT | Credit ledger / WhatsApp bill | Malayalam |
|---|---|---|---|---|---|
| Vyapar | Mobile free; Silver ₹283/mo, Gold ₹308/mo yearly (~₹3.4–3.7k) [V] | Android, iOS, Win, Mac; offline claimed [V] | Not mentioned | Yes / Silver+ [V] | Tutorials only; app English/Hindi [V-sec] |
| myBillBook | Silver ₹399/yr (Android, 1 device); POS only in Pro Max (from ₹570/mo) [V] | Android, iOS, web | **No** [V] | Yes / Yes [V] | No [V-sec] |
| Swipe | Free; PRO ~₹2,999, RISE ~₹5,499 [?] | Android, web | — | — | — |
| **Zoho POS for Restaurants** | **Free up to ₹12L invoices/yr**; paid tiers unpublished [V] | Win + Android register offline; web admin online-only [V] | Yes [V] | — | Not mentioned |
| Loyverse | Free core; paid add-ons; free history = 31 days [V] | Android/iOS; offline limited [V] | KDS free [V] | No | No [V] |
| Petpooja Lite / Base | Lite unpublished; Base ₹12k [V] | Lite: phone + BT printer, **no offline**, takeaway only [V] | Yes | E-bill in ₹10k+ add-on [V] | No evidence |
| DineOpen (Kochi page) | From ₹899/mo [V] | 58/80mm BT/USB/LAN; offline [V] | Yes | Ledger only in Growth [V] | Voice ordering claim [V] |
| **MealNix** (Kerala) | Starter free forever, 1 branch [V] | Browser + Android | Yes [V] | — | Malayalam phone/WhatsApp support [V] |
| Kerala dealer bundle | Handheld + 58mm + 1-yr licence ₹10,500 + GST [V] | Bundled device | — | — | — |
| OkCredit (ledger only) | Free basic [V] | Phone | — | Yes, WhatsApp/SMS reminders [V] | **Yes** [V] |

**Complaints about these tools, and the opening each leaves** [V-sec unless tagged]:

| Complaint | Where | MeelMate's opening |
|---|---|---|
| Renewal costs differ from year 1 (Petpooja ₹10k, then ₹7.5k) | Petpooja | One published price, the same at renewal |
| Needs internet, or offline with limits | Petpooja Lite, Loyverse [V] | Offline billing including KOT |
| Slow support | Vyapar, myBillBook, Petpooja | A named WhatsApp support person who speaks Malayalam |
| Basics behind paywalls (31-day history, 1 device, POS only in a top tier) | Loyverse, myBillBook, Swipe [V] | Every counter basic in one plan |
| App hangs at rush hour; blank WhatsApp bills | Vyapar | A speed target on cheap hardware |
| Wrong totals, data loss | myBillBook, Vyapar | Server-side tax maths, bills locked after close, backups, export |
| Fragile Bluetooth printing | General | A tested printer list plus the live printer status MeelMate already has |

## 4. What to build for small shops (ranked)

| # | Item | Type | When | Notes |
|---|---|---|---|---|
| 1 | **Quick bill / counter mode** (§2.1): one-tap add, Cash/UPI pay-and-print, change keypad, favourites, short codes, POS opens on counter | M | **Must** | Biggest daily pain |
| 2 | **GSTIN guard + FSSAI "Lic./Reg." label + FSSAI nudge** (§2.2) | L | **Must** | Small backend slice |
| 3 | **Credit ("pattu") ledger:** "On credit" payment, customer name + phone, balance, part payments, `wa.me` reminder | M | **Must** before selling to tea shops and meals hotels | OkCredit and myBillBook set the bar |
| 4 | **Expenses + today's profit:** quick entry (gas, milk, vegetables, wages, advance), in day close and the dashboard | M | **Must** | SOFTWARE_FIRST item 5 |
| 5 | **Windows print agent tested on real hardware** | M | **Must** | Pilot counter is Windows (already BRAIN Phase 3 #2) |
| 6 | Receipt fixes: 80mm wrap, one SAC line, logo, footer | M | Must | |
| 7 | **WhatsApp bill:** signed receipt link via `wa.me` | M | 3 mo | Phase 3 #6 |
| 8 | **Reports v3:** item, category, hour, month; integer qty; owner phone view + nightly WhatsApp summary | M | 3 mo | Phase 3 #8 |
| 9 | **UPI tally at day close:** enter the soundbox / UPI-app total, show the difference from POS UPI | M | 3 mo | UPI is ~85% of payment volume [V-sec] |
| 10 | **Malayalam item names on KOT** (raster), then Malayalam UI | N→M | 3 mo (KOT) | No national app has it. Some kitchens also need Hindi/Bengali for migrant staff [V-sec]; ask each shop |
| 11 | **Goods vs restaurant service per item** (HSN + rate), optional second invoice series; MRP field; sell by kg | L | 3 mo | Cool bars, bakeries, ice cream (see §6) |
| 12 | Menu admin speed: list view, inline price, bulk price change, Excel import, veg/non-veg switch | M | 3 mo | |
| 13 | **Android phone + Classic Bluetooth 58mm printing.** A browser can't drive Classic-Bluetooth (SPP) printers; Web Bluetooth reaches only BLE [V-sec] | M | 3 mo | Through `meelmate-app` or an Android print agent. The default setup for the smallest shops |
| 14 | Simple purchase entry ("milk ₹600 from X"), not full purchase orders | M | 3 mo | |
| 15 | Staff advances, monthly wage sheet, Welfare Fund line | N | Later | Kerala Welfare Fund ₹50 + ₹50 a month [V-sec] |
| 16 | Composition quarterly turnover report (CMP-08) | L | Later | For composition shops |

## 5. Pricing (proposal, not market fact)

**What shops pay today (ex-GST, per year):**
- **Free:** Loyverse, Vyapar mobile, Swipe, Zoho Restaurant under ₹12L, MealNix Starter, OkCredit.
- **₹399:** myBillBook Silver.
- **₹3.4–4k:** Vyapar Silver/Gold, myBillBook Plus/Pro.
- **₹10–12k:** Petpooja Base, DineOpen, dealer bundles with a device.
- A tea shop already pays about ₹1,500 a year for a UPI soundbox [V-sec].

**Proposal: a "Counter" plan below Basic in `TIERS.md`, ~₹2,999 a year** (or ₹299/mo).
- **Includes:** 1 outlet; unlimited bills, users and devices; KOT + bill printing; tokens; offline; all GST bill types; UPI QR; credit ledger; expenses/profit; item reports; day close; owner phone view; Malayalam WhatsApp support.
- **Renewal:** the same price, published.
- **Standard (₹8–15k)** adds tables, recipe stock, purchase orders, KDS screens and branches.
- **Free tier:** none at launch. Offer a 30-day full trial. Revisit a capped free tier after ~20 shops, once support cost per shop is known.
- **Setup:** on-site setup in Malappuram plus a tested printer kit, at cost or through a local dealer.

## 6. Compliance notes for small shops

- **GST threshold.** Restaurant service is a *service*, so the limit is **₹20L**, not ₹40L. Kerala is not an excluded state, and ice-cream makers are excluded from the ₹40L goods limit (Notification 10/2019-CT) [V].
- **Composition.** For restaurants without alcohol, up to ₹1.5 Cr; 5% of turnover; Bill of Supply with the legend (already built); "composition taxable person" on the signboard [V-sec].
- **Goods vs service.**
  - Ready-made ice cream in a parlour is a supply of *goods* (Circular 164/20/2021) [V-sec].
  - GST 2.0 rates from 22 Sep 2025 [V-sec; confirm on CBIC]:
    - Ice cream, cakes and pastries (HSN 1905): 5%.
    - Namkeen: 5%.
    - Sugary or flavoured aerated drinks: 40%.
  - Goa AAR (Cremeux Bakeries, 2026), binding only on that applicant [V-sec]:
    - Bakery shelf items are goods.
    - Made-to-order pizza is restaurant service.
    - Separate invoice series are allowed.
  - **Have a CA confirm** cool-bar bottled drinks before building item 11.
- **FSSAI:** "Licence or Registration" number on bills since 1 Jan 2022 [V-sec]; see §2.2.
- **Kerala enforcement.** GST Intelligence actions on bakeries (2022) and bar hotels (2025) [V-sec]. Locked bills with no numbering gaps are a selling point. Never build "hide/delete bill".

## 7. Ask ~10 shops before building items 3, 10, 13

- Is the counter device Android or Windows?
- Which printer model? Classic Bluetooth or BLE?
- Do they keep credit tabs for regulars?
- Which language does the kitchen read?
- Would they pay yearly or monthly?
- Do they use a UPI soundbox?

## Durable facts (merge into RESEARCH.md)

- FSSAI on bills means the "Licence **or Registration**" number. Basic registration covers turnover up to ₹12L.
- Zoho POS for Restaurants (Zoholics India 2026) is free up to ₹12L of invoices a year, with KOT, tables and an offline Windows/Android register [V].
- myBillBook has no KOT/KDS [V]. Petpooja Lite has no offline billing [V].
- MealNix (Kerala) has a free Starter plan [V]. OkCredit is free and in Malayalam [V].
- Restaurant GST registration threshold is ₹20L (service). Ice cream is excluded from the ₹40L goods limit [V].
- Web Bluetooth reaches BLE printers only. Classic-SPP printers need a native app or agent [V-sec].

## Sources (accessed 2026-10-23)

**Competitors**
- Zoho: https://help.zoho.com/portal/en/community/topic/introducing-zoho-pos-for-restaurants · https://www.zoho.com/pos/pricing.html
- myBillBook: https://mybillbook.in/s/restaurant-pos-software/ · https://mybillbook.in/pricing-plans · https://freetrial.mybillbook.in/silver-plan-for-android.html
- Vyapar: https://vyaparapp.in/pos-software/restaurant · https://vyaparapp.in/free/billing-software-kerala · https://www.capterra.com/p/180579/Vyapar/reviews/
- Petpooja: https://blog.petpooja.com/industry-business-guides/petpooja-pos-types-lite-android-local-electron-comparison/ · https://www.petpooja.com/pricing · https://www.techjockey.com/reviews/petpooja-pos
- Loyverse: https://loyverse.com/pricing · https://help.loyverse.com/help/offline-work-of-pos
- DineOpen: https://www.dineopen.com/pos/kochi · https://www.dineopen.com/pricing
- MealNix: https://www.mealnix.com/pricing · https://www.mealnix.com/page/best-restaurant-pos-software-in-kerala
- Others: https://okcredit.in/faq · https://m.indiamart.com/proddetail/android-handheld-pos-p10-without-scanner-xenia-mobi-1-year-license-2856789291333.html · https://cms.phonepe.com/en/mx/merchant-help/phonepe-smartspeaker/about-phonepe-smartspeaker/what-are-charges-applicable-phonepe-smartspeaker

**GST**
- https://www.gstcouncil.gov.in/sites/default/files/2024-05/notfctn-10-central-tax-english-2019.pdf
- https://www.gstcouncil.gov.in/sites/default/files/2024-06/circular_20no._20164_2021_gst.pdf
- https://www.taxheal.com/gst-2-0-next-generation-reform-streamlined-notifications-issued-for-gst-rates-and-exemptions-w-e-f-september-22-2025.html
- https://studycafe.in/aar-holds-bakery-products-as-supply-of-goods-fresh-pizza-preparation-as-restaurant-service-420701.html
- https://cleartax.in/s/gst-composition-scheme-restaurants

**FSSAI**
- https://foodsafetyworks.com/news/fssai-order-mandatory-declaration-of-fssai-license-registration-number-on-cash-receipts-invoices-cash-memo-bills-etc-by-all-food-businesses/
- https://cleartax.in/services/fssai-license/p

**Payments and labour**
- https://www.freepressjournal.in/tech/upi-commands-largest-share-of-transaction-volume-at-855-in-2025-2nd-half-rbi-report
- https://www.greythr.com/notifications/kerala-shops-and-establishments-labour-welfare-fund-contribution-revision/

**Printing**
- https://caniuse.com/web-bluetooth
