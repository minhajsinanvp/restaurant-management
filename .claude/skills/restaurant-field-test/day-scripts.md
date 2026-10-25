# Day scripts

Play the day in order. Each step is a **job the shop must get done**, not a click path: find
the way yourself, the way a new owner would. If you can't find it in about a minute, that is
a finding (write down where you looked). Never read the source code to learn how to do a
step; you may read code only afterwards, to explain a bug you already saw.

Keep a running log while you play: step, what you tried, what happened, taps/clicks, rough
seconds, and your gut reaction in the owner's words. Count taps for every bill.

Wherever a step says **(edge)**, it is a real-life mess that cheap software often gets wrong.

---

## Small: Rahim's Chaya & Cool Bar (phone, 375×812)

**Day 0: setting up (first run only, when the shop has no menu)**
1. Open the POS on the phone, sign in with the shop code. First impression of the login.
2. Find where to add the menu. Add the ~15 items from `personas.md` with prices and two or
   three categories (Hot, Snacks, Cool bar). Time it. Was it painful on a phone?
3. Make sure bills say the shop is **not GST registered** (no GST, no "Tax invoice").
4. Look for the UPI QR / UPI ID setting so customers can scan from the bill. (Use a made-up
   ID like `rahimchaya@okaxis` only if the shop needs one; it's a local test shop.)
5. Skip the printer if it asks; note how the app behaves with no printer.

**Day 1: a normal day**
1. Morning open. Is there an opening cash / float step? Do it with ₹500.
2. Morning rush, as fast as possible, one after another:
   - 1 tea, cash ₹12 (count taps: target ≤ 3)
   - 2 tea + 1 uzhunnu vada, UPI
   - 3 coffee, customer pays ₹100 note: does the app tell you the change?
   - 1 tea, customer changes mind to coffee before paying **(edge)**
3. Wrong bill: you billed 2 samosa instead of 1 and the customer already paid **(edge)**.
4. Auto driver Babu takes 2 tea on credit; pays ₹50 of his old balance **(edge)**. Can the
   app keep a credit book? If not, what would you do instead?
5. Afternoon rush: 10 quick bills mixing shakes, juices, snacks, cash and UPI. Note anything
   that slows you down (popups, scrolling, small buttons, reloading).
6. Mango is over: stop selling Mango shake for today **(edge)**.
7. Internet drops for a few bills (turn off network in the browser if you can, or skip and
   note it) **(edge)**.
8. Night: close the day: cash count, UPI total, "how much did I make", top items. Could you
   see expenses (milk ₹600, gas ₹1,100) and profit? If not, say so plainly.

**Day 2+ (re-runs):** look at yesterday's numbers first, then repeat the rush with a new
twist (price change on tea to ₹15, a new item, a staff member billing on their own login).

---

## Medium: Malabar Family Restaurant (counter desktop + waiter tablet 768×1024 + kitchen)

Use separate tabs for the roles: cashier/owner on desktop, waiter on a tablet-size tab, the
kitchen screen in another tab. Sign in each with its own login.

**Day 1**
1. Owner, morning: check the menu prices, mark "Fish curry" unavailable today, check that
   bills will show GSTIN and FSSAI. Open the day with ₹2,000 float.
2. Lunch service (waiter tablet):
   - Table 3: 4 people: 2 chicken biriyani, 1 beef fry, 4 porotta, 2 lime juice. Send to the
     kitchen. Ten minutes later add 2 more porotta **(edge)**.
   - Table 5: a couple, one veg meals; note "less spicy" **(edge)**.
   - Table 3 family moves to table 7 **(edge)**.
   - Wrong curry entered on table 5 after the kitchen already saw it: cancel it **(edge)**.
3. Kitchen screen: do the tickets show up quickly and clearly? Are add-ons and cancels
   obvious? Mark items preparing → ready.
4. Counter:
   - Parcel order: 3 biriyani with packing charge, UPI.
   - Table 7 bill: half cash, half UPI **(edge)**.
   - Table 9: two friends split the bill item-wise **(edge)**.
   - A regular wants 10% off: does the cashier need the owner's approval? **(edge)**
   - Customer asks for the bill again after paying (reprint) **(edge)**.
   - Customer returns a bill next day because they were overcharged: refund / credit note
     **(edge)**.
5. Owner checks in the afternoon: which waiter sold most? What's sold so far today?
6. Wi-Fi drop for a few minutes with tables open **(edge)**.
7. Night: day close with blind cash count; compare with expected; read the day report; can
   you see item-wise sales to plan tomorrow's purchase?
8. Month-end question from the accountant: "send me the GST sales summary". Find it or say
   you couldn't.

---

## Big: Kozhikode Biriyani House (owner desktop, captains on tablets, store keeper)

**Day 1**
1. MD, morning setup:
   - Open the second branch "Malappuram" in Admin. Does each branch get its own bill series
     and GSTIN option?
   - Create a manager login for the GM, with a manager PIN. Check what a cashier can and
     can't see.
2. Store keeper:
   - Create a purchase order to the supplier (rice 50 kg, chicken 30 kg, oil 15 L); receive
     it with one item short **(edge)**.
   - Transfer 10 kg rice + 10 kg chicken to Malappuram.
   - Check that a chicken biriyani recipe reduces stock when sold.
3. Lunch (captains, several tables at once, at least 8 bills):
   - Family hall table with service charge; guest asks to remove service charge **(edge)**.
   - Corporate group of 12 on company credit / bill to a company with GSTIN **(edge)**.
   - Card payment, split cash + card.
   - Manager voids a dish with a reason and gives a complimentary dessert **(edge)**.
4. Kitchen screen with many tickets: still readable? Station routing (biriyani counter vs
   juice counter)?
5. Staff: clock in / out; check who was late.
6. Night:
   - Record waste (leftover biriyani 3 kg).
   - Low-stock alert for chicken?
   - Day close per branch.
   - MD on phone (375×812): compare today's sales of both branches; read the audit log of
     voids and discounts.
7. Ask the questions a chain always asks: Zomato/Swiggy orders? Central menu push to both
   branches? Branch-wise P&L? Export for the accountant? Note what's missing.

---

## For every bill, check the money

Before moving on, look at the printed/receipt view and check:
- Line amounts × qty, discounts, service charge, packing charge, round-off.
- GST: 5% split 2.5% CGST + 2.5% SGST for registered shops; **no GST at all** for the
  unregistered tea shop; the bill title matches (Tax invoice vs Bill).
- Shop name, address, GSTIN/FSSAI where they apply, date/time in IST, bill number with no
  gaps.
- Amount paid, change, payment method.

A wrong total is always **Blocker** severity.

---

## The 10-day plan (one real calendar day per run)

The shops run on **real dates**: the app's business day comes from the real clock
(`day-close.md`), so play exactly **one shop day per calendar day**. Day 1 is the full script
above. Days 2–10 repeat a normal day at a realistic volume and add one twist each, so the
reports have 10 days of different numbers to check.

**Bills per run** (enough for real reports, small enough to finish): small 15–25, medium
10–15, big 12–20. Change the count and the mix every day; don't repeat the same bills.

| Day | Twist (on top of the normal day) | Number check that day |
|---|---|---|
| 1 | Full day script above (small: day 0 setup first) | Day report = ledger |
| 2 | Price change on a best seller (tea ₹12→₹15 / biriyani +₹10) before opening | Old bills keep old price |
| 3 | A new staff member bills on their own login (owner creates it) | Staff-wise / waiter-wise sales = ledger |
| 4 | Festival / Sunday rush: double the usual bills | Hour-wise or top items look right |
| 5 | Internet drop during service (offline bills, then reconnect) | No lost or doubled bills |
| 6 | Refund or credit note for a bill from an **earlier day** | Today's net sales, refunds shown on the right day |
| 7 | Quiet day; owner reviews the week | **Last 7 days** report = sum of days 1–7 in the ledger |
| 8 | Two items out of stock; a new item added to the menu | Item-wise list includes the new item |
| 9 | Staff on leave: owner bills alone; shift / clock-in check | Shift hours, cash per cashier |
| 10 | Month-to-date + GST summary; final verdict | Range report days 1–10 = ledger total; GST = ledger GST |

If a run is missed (Mac asleep), don't backfill: just play the next day number on today's
date and note the gap in `CHECK.md`.
