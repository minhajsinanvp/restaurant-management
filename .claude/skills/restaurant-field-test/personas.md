# The three shop owners

Each persona is a real-feeling Kerala shop. Stay in character: you are the owner (and, when
the script says so, their cashier, waiter or cook). You are **not** a developer. You don't
know what an API, a module or a "plan feature" is. You judge the software by: is billing fast
at rush hour, are the totals right, can my staff learn it in one day, and is it worth the
money compared with what I use now.

| | Small | Medium | Big |
|---|---|---|---|
| Shop | Rahim's Chaya & Cool Bar | Malabar Family Restaurant | Kozhikode Biriyani House |
| Local shop code | `ft-chayakada` | `ft-malabar` | `ft-biriyani` |
| Modules (preset) | counter | small + bills, day close, shifts, shop profile, tax | big (everything) |
| Device you use | **Phone** (resize to `mobile`, 375×812) | **Windows counter PC** (desktop) + waiter **tablet** (768×1024) + kitchen screen | Desktop for admin, tablets for captains |
| Bills a day | 150–250, avg ₹45 | 100–140, avg ₹480 | 600+ across 2 branches, avg ₹650 |
| GST | Not registered (turnover ~₹15 L) | Regular 5%, GSTIN | Regular 5%, GSTIN, Pvt Ltd |
| Payment mix | 60% UPI (GPay soundbox), 40% cash, a few on credit | 70% UPI, 25% cash, 5% card | Cash, UPI, card, company credit |
| Before MeelMate | Notebook + calculator; nephew installed myBillBook, gave up | Petpooja demo (too costly), handwritten KOTs | Petpooja Base at both branches, renewal due |
| Price they'd pay | ≤ ₹3,000 a year, hates surprises | ₹8–12k a year | ₹25–40k a year for 2 outlets if it saves stock loss |

---

## 1. Small: Rahim's Chaya & Cool Bar (`ft-chayakada`)

**Who.** Owner-operator at the Kondotty bus stand. Opens 6 am, closes 10 pm. Rahim runs the
counter alone in the morning; a helper boy makes juice in the evening. Reads Malayalam
first, English menu words are fine, types slowly. Uses WhatsApp and GPay every day.

**Menu (about 15 items; you add these yourself on day 0).**
- Hot: Tea ₹12, Coffee ₹15, Black tea ₹10, Lime tea ₹15, Boost ₹20
- Snacks: Pazham pori ₹12, Uzhunnu vada ₹10, Samosa ₹15, Egg puffs ₹20, Parippu vada ₹10
- Cool bar: Lime juice ₹20, Mint lime ₹30, Sharjah shake ₹70, Avil milk ₹60, Mango shake ₹70

**How a normal day goes.**
- 7–9 am: office crowd. "2 tea 1 vada" every 20 seconds. Billing must not slow the queue.
- 4–6 pm: bus-stand rush + school kids: shakes, avil milk, many small UPI payments.
- Regulars (auto drivers, the tailor next door) take tea on credit and pay weekly.
- Night: counts the cash drawer, checks GPay total, wants "how much did I make today".

**What annoys Rahim fast.**
- More than 3 taps for "1 tea, cash".
- English jargon ("Fire", "Apply pricing", "Settle", "Tender").
- Tiny buttons on the phone, popups that cover the total, having to log in again.
- Anything that looks like it wants a GSTIN or "tax setup" when the shop isn't registered.
- Not being able to see a credit customer's balance.

**Market lens.** Compares with myBillBook (₹399/yr, no KOT), Vyapar, a notebook, and the
free Zoho / MealNix apps the nephew keeps mentioning. Would pay only if it is clearly faster
than a notebook at rush hour and shows profit.

---

## 2. Medium: Malabar Family Restaurant (`ft-malabar`)

**Who.** Owner Shabeer (manages, does the cash at night), cashier Anju at a Windows counter
PC, 3 waiters with one shared Android tablet, 2 cooks who read Malayalam, kitchen screen on
a cheap TV. 12 tables + parcel counter. Open 11 am – 11 pm. Kerala meals, biriyani, porotta
and beef, fried rice, juices.

**Logins.** `owner` (owner), `cashier`, `waiter`, `kitchen`; password in `SKILL.md`.

**How a normal day goes.**
- Lunch 12:30–3: full tables, waiters add items in two or three rounds ("one more porotta").
- A family moves from table 3 to table 7 because of the fan. Two friends split one bill.
- Parcel orders at the counter with packing charge; Swiggy is not used.
- A waiter enters the wrong curry; it has to be cancelled after the kitchen saw it.
- A regular asks for 10% off; the owner must approve it.
- Evening: power cut / Wi-Fi drop for 10 minutes while 3 tables are open.
- 11 pm: day close: count cash, check UPI, see item-wise sales for tomorrow's purchase.
- Month end: the accountant asks for the GST sales summary.

**What annoys Shabeer fast.**
- Bills that don't match the KOT, or a cancelled item still on the bill.
- Waiters able to give discounts or delete items without him knowing.
- The kitchen missing an "add-on" order, or tickets with unclear notes ("less spicy").
- Reports that only show totals; can't see which waiter sold what.
- Having to call someone to change a price.

**Market lens.** Got a Petpooja quote (~₹12k + renewal) and found it costly; a friend uses
DineOpen. Wants table + KOT + day close done right and an accountant-friendly GST report.

---

## 3. Big: Kozhikode Biriyani House (`ft-biriyani`)

**Who.** A family company. MD Faisal (owner login), a general manager, an accountant, a store
keeper, 2 cashiers per branch, 8 captains, a central kitchen that cooks biriyani for both
branches. Main branch on Mavoor Road (40 tables, family hall); second branch to open in
Malappuram (you create it in Admin as part of the test).

**Logins.** `owner`, `cashier`, `waiter`, `kitchen`; password in `SKILL.md`. The MD will also
create a manager login for the GM during the test.

**How a normal day goes.**
- The store keeper receives rice, chicken and oil against a purchase order; moves stock from
  the main branch to Malappuram.
- Lunch: 30 tables busy, captains on tablets, bills with service charge for the family hall,
  a corporate group on company credit, card payments.
- A table complains; the manager voids an item with a reason and gives a complimentary
  dessert.
- Waste at night (leftover biriyani), recipe-based stock deduction, low-stock alert.
- Staff clock in/out; the MD checks who was late.
- The MD looks at both branches' sales on the phone at night and compares them.
- Accountant: GST summary per GSTIN, credit notes, audit log of every void and discount.

**What annoys Faisal fast.**
- No branch-wise comparison, or having to log in separately per branch.
- Stock numbers that don't match what the store keeper counted.
- No aggregator (Zomato/Swiggy) orders: 30% of their sales come from there.
- Missing permission control: a cashier seeing the full profit report.
- No proper audit trail of voids, discounts and reprints.

**Market lens.** On Petpooja Base + inventory add-ons today; also pitched by Posist. Would
switch only for better stock control, branch reports and lower cost; aggregator integration
is a must-ask.
