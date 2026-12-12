# Production vs Sales — MeelMate ERP V2

What went into the kitchen compared with what came back as sales, so the owner sees **where stock
leaked, how much and what it cost**. One new **shop admin** module inside today's MeelMate,
switched on per shop. Not a separate app, not v3.

Status: **step 0 + slice 1 built 2026-12-12** (branch `production-vs-sales`, not deployed); slices 2–4 not built. Choices made (2026-11-26 → 2026-12-12):

| # | Choice |
|---|---|
| 1 | Production = **stock given to the kitchen**, not batches typed by the kitchen |
| 2 | Recipe amounts are a **range** (rice 190–230 g a plate). Inside or below = OK; above = **Over**, flagged |
| 3 | Two ways per dish: **pot dish** (biriyani, curry, rice) or **one by one** (burger, juice, omelette) |
| 4 | Sizes: set the small size; a bigger size = small × a multiple, **or** its own recipe |
| 5 | **Usable %** after cleaning set once on the **stock item** (onion 85 %, chicken 75 %) |
| 6 | Track **everything**, secret masala too: as ingredients or as a fixed ₹ amount per plate. No 80 % shortcut |
| 7 | Proper weights: weigh each ladle / scoop once, pots on a scale, meat as pieces per kg. No hand guesses |
| 8 | Plates sold come **from the bills**. Nobody counts plates by hand |
| 9 | **Kitchen staff use nothing** (the chef has no login). The **shop owner or shop admin** (roles `owner` / `manager`) does everything, the close included: enters leftover, waste and staff meals and asks the kitchen in person |
| 10 | **No rent, salary or current** here. Purely production vs sales |
| 11 | Only the **shop owner and shop admin** (`owner` / `manager`) see costs and gaps; cashier, waiter, kitchen and staff roles get 403 |
| 12 | **Old recipe removed for all shops** (2026-12-12). A new recipe lives only in Production; no shop's stock goes down on a sale any more |

## Module switch

`inventory.production` — area Stock, depends on `inventory.stock`, off by default, not in any
preset except `everything`. Gated like every module (`HasPlanFeature`, `ROUTE_MODULES`).

## 1. Setup (owner, once)

### Stock item: usable % (new field)

`StockItem.usable_pct` Decimal(5,2), 1–100, default 100.

```
Onion   bought 1 kg @ ₹40   usable 85 %  →  850 g usable  →  real cost ₹47.06 a kg usable
Chicken bought 1 kg @ ₹240  usable 75 %  →  750 g usable  →  real cost ₹320 a kg usable
```

Recipes are written in **usable** weight. Cost per usable unit = `cost_per_unit ÷ (usable_pct/100)`.
Given-to-kitchen is entered in **bought** weight; MeelMate converts.

### Dish: how it is made (new field)

`MenuItem.make_mode` = `piece` (default, one by one) | `pot`.

### Recipe: new, inside Production (the old recipe is removed — see § Old recipe removed)

New `ProductionRecipeLine`: `tenant`, `menu_item`, `variant` (null = base / small size),
`stock_item`, `qty_min`, `qty_normal`, `qty_max` (usable units; `qty_min ≤ qty_normal ≤ qty_max`,
min / max default to normal), unique (`menu_item`, `variant`, `stock_item`). Old recipe entries are
**not copied**: the owner sets every recipe fresh in Production.

```
Chicken biriyani (pot, small)      min     normal   max
  Rice (usable)                    190 g   200 g    230 g
  Chicken (usable)                 150 g   160 g    175 g
  Ghee                              10 g    12 g     15 g
  Biriyani masala (house mix)       18 g    20 g     22 g
Burger (piece)
  Bun                               1       1        1
  Patty                             95 g   100 g    105 g
  Sauce                             15 g    20 g     25 g
```

### Sizes

A bigger size = base recipe × its multiple (`MenuItemVariant.recipe_share`, kept and reused:
Half 1 × / Full 1.5 ×), **or its own recipe** (lines with `variant` set). If a size has its own lines
they are used instead of base × multiple.

### Secret masala

Either (a) a stock item the shop makes itself ("Biriyani masala", cost per kg typed by the owner)
used in recipes like any ingredient, or (b) `MenuItem.extra_cost_per_sale` Decimal(12,2) — a fixed
₹ per plate added to the cost (shown as "Other (owner set) ₹8"). Both may be used.

### Weights helper (no new data, setup screen only)

A small "weigh once" helper on the recipe screen: "1 ladle rice = __ g", "1 kg chicken = __ pieces".
The owner types the weighed value; it fills the recipe amount. Nothing is stored except the result.

## 2. Each day (shop owner / shop admin)

Day = the shop's **business day** (ends at `Tenant.day_ends_at`, default 5 am; `business-day` plan).

### a. Given to kitchen (morning and any time)

New `StockMovement.Kind.KITCHEN_ISSUE`. Owner picks stock items + bought qty; store stock goes down.
Screen: Shop admin → **Production** → **Give to kitchen**.

### b. Pot made (pot dishes only, optional but needed for per-dish gaps)

New `ProductionPot`: `tenant`, `branch`, `business_date`, `menu_item`, `variant` (null = small),
lines `ProductionPotLine(stock_item, qty_bought)`, `note`, `created_by`. MeelMate shows
**plates expected** (min–max) from the pot ÷ recipe range.

```
Biriyani pot 1 · Rice 10 kg · Chicken 10.7 kg (bought) → 8 kg usable
  Rice  10,000 g ÷ 190–230 g  = 43–52 plates
  Chick  8,000 g ÷ 150–175 g  = 45–53 plates
  Expected plates            = 45–52  (the tighter of the two)
```

### c. Close (shop owner / shop admin, after the last bill; the kitchen does not close)

New `ProductionClose` per business day: kitchen **leftover** per stock item (weighed, bought units)
and per pot dish (plates), **waste** (uses today's waste kinds: prep / plate / spoiled / expired /
other), **staff meals** (plates per dish). Once saved the day is locked (edit = new line with a
reason, AuditLog `production.close.update`).

## 3. Owner's report (next morning)

Shop admin → **Production** → day picker. Two tables.

### By stock item (always works)

```
                 Given   Left   Used    Should use (from bills)   Result
Rice   (kg)      12.0    1.2    10.8    8.6 – 10.4               Over 0.4 kg · ₹32
Chicken (kg)     11.0    0.5    10.5    9.6 – 11.2               OK
Onion   (kg)      6.0    0.4     5.6    5.5 – 6.8                OK
```

`Used = given + yesterday's left − today's left − waste − staff meals` (all in usable units).
`Should use = Σ sold × recipe (min … max)`, sizes and own-size recipes included, from paid and
unpaid bills of that business day (voided lines excluded). **Over** only when Used > max;
₹ = over qty × usable cost that day (cost frozen at close).

### By pot dish (when pots were entered)

```
Biriyani   expected 45–52 · sold 44 · left 3 · waste 1 · staff 1 = 49 accounted → OK
Ghee rice  expected 30–34 · sold 25 · left 2 · waste 0 · staff 0 = 27 → 3 plates missing · ₹180
```

Missing = expected **min** − accounted, only when > 0. The owner taps a line to add a note after
talking to the kitchen ("extra rice to table 4 party") — `ProductionNote`, shop owner / shop admin only.

### Week / month view

Same two tables summed, plus "top 5 leaks this month" by ₹.

## API (`/api/v1/production/`, roles `owner` + `manager` only, tenant + branch scoped)

| Method | Path | What |
|---|---|---|
| GET/POST | `issues/` | given to kitchen (POST: `[{stock_item, qty}]`, `business_date`) |
| GET/POST | `pots/` · PATCH `pots/<id>/` | pot made + lines |
| GET/PUT | `close/<date>/` | leftover, waste, staff meals for the day |
| GET | `report/?from=&to=` | stock-item table + pot-dish table + totals |
| POST | `notes/` | owner note on a report line |

Recipe (built, slice 1):

- `GET production/recipes/` → every active dish: `menu_item_id`, `name`, `category`, `currency_code`,
  `make_mode`, `has_recipe`, `line_count`, `sizes[]` (below).
- `GET production/recipes/<menu_item_id>/` → `make_mode`, `extra_cost_per_sale`, `has_recipe`,
  `sizes[]`, `lines[]` (`variant_id` null = main recipe, `stock_item_*`, `unit`, `cost_per_unit`,
  `usable_pct`, `usable_cost`, `is_active`, `qty_min` / `qty_normal` / `qty_max`).
  `sizes[]` = each active size (or one row with `variant_id` null for a dish without sizes):
  `price`, `recipe_share`, `own_recipe`, `cost_min` / `cost_normal` / `cost_max` (null when a cost is
  missing or no recipe), `cost_pct`, `missing_costs[]`.
- `PUT production/recipes/<menu_item_id>/` body `{make_mode?, extra_cost_per_sale?, lines: [{variant_id?,
  stock_item_id, qty_min?, qty_normal, qty_max?}]}` replaces the whole recipe (all sizes, ≤ 80 lines);
  blank min / max = normal; 400 `validation_error` for min > normal > max, a duplicate, a size of
  another dish, another shop's or a removed stock item. Audit `production.recipe.save`
  (`name`, `before[]`, `after[]`, `make_mode`, `extra_cost_per_sale`; only when something changed).
- `DELETE production/recipes/<menu_item_id>/` → recipe + settings gone; 404 when there was none;
  audit `production.recipe.delete`.
- `make_mode` and `extra_cost_per_sale` live on `ProductionDish` (one row per dish, made on the first
  save), not on `MenuItem`. `usable_pct` goes on the existing stock item create / edit.
- Roles: `Cap.PRODUCTION_MANAGE` = owner + manager. Module gate `inventory.production`.
- Web: Admin → Inventory → **Production** (`/admin/production`): dish list with plate cost per size
  and % of price, search; side panel with Pot dish / One by one, main recipe rows (ingredient, then
  lowest / normal / highest, unit, live cost), each size "Main recipe × share" or "Its own recipe"
  (starts as main × share), other cost per plate. Stock → Edit has "Usable after cleaning (%)".
- Not built yet in slice 1: the "weigh once" helper. Errors use the standard envelope
(`api-envelope.md`); amounts in the shop's `currency_code`, no symbols stored.

## Build order (each slice ships alone)

0. **Remove the old recipe** (all shops, see below). Prod check 2026-12-12: only `bigdaycafe`
   (active) and `vp` (trial) have old recipes (33 each, 6 stock items, 0 / 1 sale deductions in
   30 days); both are demo data per the user. Mazak and every other shop have none. Safe to remove.
1. **Setup:** new recipe in Production (range, own-size recipe), usable %, make mode, masala ₹;
   Item profit report reads the new recipe.
2. **Given to kitchen + close entry.**
3. **Report by stock item** (day / week / month).
4. **Pots + report by pot dish + notes.**

## Old recipe removed (decided 2026-12-12, all shops)

| What | After removal |
|---|---|
| Old recipe screen (Admin → Stock → recipe links) | gone |
| Stock going down on each sale (`sale_deduct`) | **stops for every shop**, module on or off |
| Oversell gate from recipes ("not enough stock" on POS) | gone |
| Restock on void / credit note by recipe | gone |
| Item profit report | reads the **new** Production recipe; dishes with no new recipe show cost "—" |
| Clear shop data / Kerala demo "recipe links" | dropped from those tools |
| Old `RecipeComponent` rows | **kept in the database, not deleted**, no screen or API; a later migration may drop them only when the user says |

Stock then goes down only by Give to kitchen, waste, adjust and transfer.

## Stock and sales while the module is on (decided 2026-12-12)

- Store stock goes down **only on Give to kitchen**; bills only feed "should use".
- **Fresh start:** `Tenant.production_since` (date) is set when the switch is turned on. Reports and
  "should use" count only bills from that business day on; older sales are ignored.
- "Should use" = Σ sold × the new Production recipe range.

## Open

- Shops with branches: one kitchen per branch (no separate kitchens inside one branch yet; that is
  the `shop-kitchen-counters` plan).
