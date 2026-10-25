# Notebook, number check and report

Everything goes in `docs/v2/field-tests/<shop code>/` (kept out of git; it's a local
notebook the user opens to check). Never delete or rewrite earlier days: only append.

```
docs/v2/field-tests/
  ft-chayakada/
    ledger.csv        every bill you made, written BEFORE you look at the app's total
    CHECK.md          one row per day: your numbers vs the app's reports
    day-01-2026-10-25.md
    day-02-2026-10-26.md
    ...
  SUMMARY.md          after day 10 (or when asked): all three shops together
```

## 1. `ledger.csv`: your own paper bill book

Work out each bill yourself, like the owner with a calculator, **before** reading the app's
total; then write what the app showed. One row per bill (a split bill = one row per part).

Header (create the file with it on day 1):

```
day,date,time,bill_no_in_app,where,items,subtotal,discount,service_charge,packing,gst,round_off,my_total,app_total,cash,upi,card,credit,status,note
```

- `items`: `2x Tea@12; 1x Uzhunnu vada@10` (qty x name @ unit price).
- `gst`: 0 for the unregistered tea shop; otherwise 5% of the taxable amount, split is
  checked on the receipt (2.5% + 2.5%).
- `round_off`: to the nearest rupee, as the shop would.
- `status`: `paid`, `credit`, `void`, `refunded`, `credit_note`, `offline_synced`.
- If `my_total` ≠ `app_total`, keep both and write why in `note`. That's a **Blocker**
  finding unless you made the mistake (then say so).

## 2. `CHECK.md`: the page the user reads first

Start the file with how to check by hand, then one row per day:

```markdown
# <Shop name> (<shop code>): number check

How to check yourself: open http://localhost:3000/admin, sign in with shop code
`<shop code>`, username `owner`, password from the skill's SKILL.md. Reports → pick the
date → compare with the row below. Bills → open a bill number from ledger.csv.

| Day | Date | Bills (mine / app) | Sales (mine / app) | Cash (mine / app) | UPI (mine / app) | GST (mine / app) | Refunds | Day close / Z | Match |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 2026-10-25 | 18 / 18 | ₹1,234 / ₹1,234 | … | … | ₹0 / ₹0 | 0 | Z-0001, variance ₹0 | ✅ |
```

- "app" numbers come from the shop's own screens (day report, Z report, bills list),
  read the way the owner would. Note which screen.
- Day 7: add a row "Week 1–7" comparing the app's **Last 7 days** with the ledger sum.
- Day 10: add a row "Days 1–10" comparing the app's date-range report and GST summary with
  the ledger sum.
- ❌ in Match means: say which number, by how much, and the bill(s) behind it.

## 3. `day-NN-YYYY-MM-DD.md`: the day's diary and findings

```markdown
# Day N: <shop name>, <date> (<twist of the day>)

**Who played:** owner / cashier / waiter / kitchen · **Device:** phone / desktop / tablet
**Bills today:** N · **Time spent:** ~N min · **Would I pay today:** ₹N/yr, because …

## How the day went (owner's words, 5–10 lines)
Plain story of the day, like telling a friend at night.

## Complaints
| # | Severity | Where (app area) | What happened | What I expected | Taps / time | Competitor does |
|---|---|---|---|---|---|---|
| 1 | Blocker | POS → bill | … | … | 7 taps | myBillBook: 2 taps |

Severity:
- **Blocker**: wrong money, lost bill, can't finish a sale, legal error on the bill.
- **Major**: slows the rush, needs a workaround, staff will make mistakes, owner can't see
  something they need daily.
- **Minor**: confusing word, ugly layout, small annoyance.

Areas (use these words, the user follows work by app area): Login · POS counter ·
POS tables · Kitchen screen · Bills & GST · Payments · Day close · Reports · Menu ·
Stock · Staff & shifts · Branches · Shop profile & tax · Printing · Offline.

## Suggestions
Numbered, each one line of what to build + why the owner wants it. Mark ones you'd pay
extra for.

## What I liked
Things to keep / sell. Short.

## Repeat check
Complaints from earlier days: still there / fixed / got used to it.

## For the developers (optional, short)
Only for Blockers/Majors: steps to reproduce, the screen URL, any console or `request_id`
error seen. You may read code here to point at the likely file, but don't change it.
```

## 4. `SUMMARY.md`: after day 10 (written by the main session)

For each shop and then together:
1. **Numbers:** did 10 days of reports match the ledger? Every mismatch with its bills.
2. **Top 10 complaints** across all days, ranked by severity × how often it hurt.
3. **Top 10 suggestions** with the persona(s) asking and the competitor that has it.
4. **Would they buy?** Price each owner would pay on day 1 vs day 10 and why.
5. **Market position** per size: where MeelMate wins, where it loses.
6. Proposed new items for `docs/v2/brain/BRAIN.md` gap list (FE/BE owner each). The main
   session copies the final version to `docs/v2/brain/audits/FIELD_TEST_<date>.md`.
