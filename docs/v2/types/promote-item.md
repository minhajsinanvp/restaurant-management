# Promote an item — MeelMate ERP V2

Asked 2026-10-31: the kitchen has food that must sell today (fish curry made in the morning,
12 plates left at 3 pm). The manager marks the dish **Promoted**. Every waiter and cashier
screen (web POS + phone app) shows it with an orange **PROMOTED** badge and a **Promoted** chip,
so staff suggest it and less is thrown away. It ends by itself at the shop's day end.
Approved design: `docs/v2/design/promote-item-design.html`.

Depends on: `catalog.md` (MenuItem), `item-availability.md` (the opposite switch),
`staff-sales.md` (`Order.taken_by`), `day-close.md` (day cutoff 05:00).

Feature keys: none new (menu = `catalog.menu`, report = `reporting`).

## Wording

"Promote" for the switch ("Promote this item", "Promote"), "Promoted" for the state, badge and
chip ("PROMOTED" upper case on the badge). No price change, never shown on the customer's bill or
the kitchen ticket.

## Model

```
MenuItemPromotion (catalog, tenant-scoped)
  id: UUID
  menu_item: FK MenuItem (CASCADE, related_name "promotions")
  started_at: datetime            # when it was switched on
  ends_at: datetime               # the shop's next day end after started_at (below)
  stopped_at: datetime | null     # when it actually ended (set by stop / removal / day-end task)
  end_reason: "" | "stopped" | "day_end" | "removed"
  started_by: FK User | null (SET_NULL)
  stopped_by: FK User | null (SET_NULL)   # null for day_end
```

- **On now** = `stopped_at is null and ends_at > now`. Reads never wait for the day-end task.
- At most one open row (`stopped_at` null) per item (partial unique constraint).
- History is kept: Reports reads past rows.
- Shop-wide (no branch), like availability.

### Day end

`ends_at` = the next 05:00 (`cashdesk.services.DAY_CUTOFF_HOUR`) in the shop timezone strictly after
`started_at`: switched on 15:10 → ends 05:00 next morning; switched on 01:30 → ends 05:00 the same
morning.

Celery beat `catalog.end_expired_promotions`, hourly at :07: every open row with `ends_at <= now`
gets `stopped_at = ends_at`, `end_reason = "day_end"`, and one audit row per shop
`catalog.item.promote_end` (actor none) `{ item_ids, names, ended_at }`.

## Read

Every `MenuItem` payload (`GET /catalog/items/`, item detail, create / update responses) gets:

```
promotion: Promotion | null      # the open row while on now, else null

Promotion {
  id: UUID,
  started_at: datetime,
  ends_at: datetime,
  started_by: StaffRef | null    # { id, username, role } (staff-sales.md)
}
```

Clients treat it as on only while `ends_at > device clock`, so a menu cached past the day end
stops showing it.

```
GET /api/v1/catalog/items/promoted/
  perms: menu.read (every staff member)
  → 200 [{ menu_item_id: UUID, promotion: Promotion }]   # on now, active items, menu order
```

Cheap list for the web POS to poll (every 60 s while the page is visible). One query.
Includes items marked not available (clients hide those, below).

## Write

```
POST /api/v1/catalog/items/<id>/promote/
  perms: catalog.write (owner / manager); others → 403 role_forbidden
  body: { promoted: bool }       # required JSON boolean
  → 200 { menu_item_id: UUID, promotion: Promotion | null }
```

| Call | Result | Audit |
|---|---|---|
| `promoted: true`, item not on | new row (`started_at` now, `ends_at` next day end); an old open row already past its `ends_at` is closed first as `day_end` | `catalog.item.promote` `{ menu_item_id, name, ends_at }` |
| `promoted: true`, already on | the same promotion back, nothing changes | none |
| `promoted: false`, on | `stopped_at` now, `end_reason` `stopped`, `stopped_by` caller → `promotion: null` | `catalog.item.promote_stop` `{ menu_item_id, name, started_at }` |
| `promoted: false`, not on | `promotion: null`, nothing changes | none |

- Unknown id, another shop's item or a removed item (`is_active` false) → 404 `not_found`.
- `promoted` missing or not a JSON boolean → 400 `validation_error`, `details.promoted`.
- A **not available** item may be promoted; POS screens hide the badge until it is available again.
- Removing an item (`DELETE` or `is_active: false`) ends its promotion (`end_reason` `removed`,
  `stopped_by` null), no separate audit row (the item update is audited).

## Report

```
GET /api/v1/reporting/promoted/
  perms: reporting.read (owner / manager)
  params: same as /reporting/staff/ (date | from + to, branch)
  → 200 {
    date_from: date, date_to: date, timezone, branch, branch_scope,   # as /reporting/staff/
    items: [{
      promotion_id, menu_item_id, name,
      started_at, ended_at: datetime | null,     # null = on now
      end_reason: "" | "stopped" | "day_end" | "removed",
      started_by: StaffRef | null, stopped_by: StaffRef | null,
      quantity: "9.000",
      by_staff: [{ user: StaffRef | null, quantity: "5.000" }]   # most first; null = not recorded
    }],                                       # every promotion overlapping the period, newest first
    by_staff: [{ user: StaffRef | null, quantity }],   # all items together, most first
    total_quantity: "13.000"
  }
```

Counted: order lines of the promoted item (all sizes), not `void`, order not `cancelled`, added
(`OrderLine.created_at`) while the promotion was on **and** inside the report period, order in the
report's `branch` (none = whole shop). Credited to `Order.taken_by` (the
person who took the order), like the staff report. Counter quick sales are orders too, so they
count under the cashier. A fixed number of queries.

## Web POS (`/pos/counter`, `/pos/ticket/<id>`)

- `isPromoted(item, now)` = `promotion` set, `ends_at > now`, and the item is available.
  "Not available" wins: such a tile shows Not available only.
- Promoted tile: class `is-promoted`, orange left edge, light orange tint, `PROMOTED` badge above
  the name. On the bill it keeps the orange edge and gets the same ring + count as any other tile
  on the bill (chili tile, mint list row).
- Chip **Promoted** with a count, first in the chip row (before ★ Top sellers), shown when at
  least one item is promoted; lists only promoted items. The screen still opens on the same chip
  as before.
- Poll `GET /catalog/items/promoted/` every 60 s while the page is visible; the result overrides
  each item's `promotion`.
- Press and hold a tile (the existing item sheet): owner / manager see a **Promote this item**
  switch ("Waiters see PROMOTED on it · since 3:10 pm · ends by itself at 5:00 am"). Cashiers
  and waiters never see it.

## Admin → Menu

- Each card: **Promote** switch under **Available**; when on, an orange `PROMOTED` pill at the
  top, an orange top edge and "Since 3:10 pm · ends 5:00 am".
- Filter chip **Promoted N** next to All / Available / Not available.

## Reports → Sales

A **Promoted items** box after Top items and before Staff: Item · Promoted (start → end / now
`ON`, "stopped by <name>") · Sold · By staff ("Anu 5 · Rahul 3"), then "Most promoted plates:
Anu, 7 · Rahul 5". Hidden when the period has no promotions.

## Phone app (`meelmate-app`, Ticket screen)

- Same rule, chip **Promoted** (count) first before All, promoted rows with an orange edge, tint
  and `PROMOTED` label above the name (orange `#ff7a33`, not the app's saffron).
- Press and hold a row (the existing sheet): owner / manager get the **Promote this item** switch.
- The menu refreshes when a table is opened or pulled down (no extra polling).

## Out of this slice

- A note or a target count ("3 of 12 sold")
- Promote per branch or per size
- Cashier / waiter switching it
- Showing promoted dishes on the public shop page or QR menu
