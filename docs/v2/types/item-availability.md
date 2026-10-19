# Item availability ("not available") — MeelMate ERP V2

A dish can't be served right now: it sold out, an ingredient is missing, the cook is away, it's
seasonal, the machine is down. The shop marks it **not available** in one tap. It stays on the
menu but can't be ordered until it is marked available again. Bulk actions cover the whole menu,
one category, or a hand-picked set.

Depends on: `catalog.md` (MenuItem), `orders.md` (add line).

## Wording

One term for every reason: **Available / Not available**. "Sold out" only fits one case (it ran
out), and staff in India already say "not available today". Use "Not available" in every UI label,
badge, filter and message. Don't use "sold out", "86", "out of stock" or "unavailable" on screen.
(`unavailable` is fine in code identifiers and the `item_unavailable` error code.)

## Field

```
MenuItem.is_available: bool   # default true
```

Two separate switches:

| field | false means | where it shows |
|---|---|---|
| `is_active` | removed from the menu (soft delete) | hidden everywhere |
| `is_available` | on the menu but **not available** right now | admin + POS show "Not available"; POS can't add it |

The menu is shop-wide, so availability is too: not available in one branch means not available
in every branch. Variants have no flag of their own (yet). Marking an item not available covers
all its sizes.

## API

Write access: `Cap.CATALOG_WRITE` (owner / manager). Read: in every `MenuItem` payload.

### One item

`PATCH /api/v1/catalog/items/<id>/` with `{ "is_available": false }`. Audited as
`catalog.item.update` with before/after (`is_available` is in the audited fields).

### Bulk

`POST /api/v1/catalog/items/availability/`

```
{
  is_available: bool,          # required
  # exactly one scope:
  item_ids?: UUID[],           # 1..500 ids
  category_id?: UUID,          # every active item in the category
  all?: true                   # every active item in the shop
}
```

- Only **active** items are touched (removed items are skipped by `category_id` / `all`).
- `item_ids`: every id must be an active item of this shop, else 404 `not_found` with
  `details.item_ids` = the bad ids, and nothing changes.
- `category_id` of another shop or unknown → 404 `not_found`.
- No scope, or more than one → 400 `validation_error`.
- Idempotent: items already in the wanted state are left alone.

Response `data`:

```
{
  is_available: bool,
  item_ids: UUID[],      # every item in scope
  changed_ids: UUID[],   # the ones that actually flipped
  updated: int           # len(changed_ids)
}
```

Audit: one row per call when `updated > 0`, action `catalog.item.availability`, payload
`{ is_available, scope: "items" | "category" | "all", category_id?, updated, item_ids }`
(`item_ids` = the changed ids, capped at 200).

### Ordering guard

`POST /api/v1/orders/<id>/lines/` with a not-available or removed item → 400 `item_unavailable`,
`details: { menu_item_id }`, message `"<name> is not available right now."` or
`"<name> is no longer on the menu."`. Raising the qty of an existing line
(`POST /orders/lines/<id>/quantity/`) is refused the same way. Lowering it is not. This also covers
offline adds replayed later.

Lines already on an order (added before the item was switched off) are **not** affected. They can
still be sent to the kitchen, billed and paid.

## Admin UI (`/admin/menu` → Items)

- Each item card has an **Available** switch. Off = "Not available" badge, red card, grey photo.
- Panel head shows "N not available" when any are off.
- Toolbar: category filter, chips All / Available / Not available (with counts), and
  **Mark all not available** / **Mark all available**. Both act on the chosen category, or on the
  whole menu when no category is chosen. The chips only change what is shown. Marking many items
  not available asks for confirmation first.
- Tick boxes on cards (+ "Select all shown") → bar: "N selected · Not available · Available · ✕".
  Changing a filter clears the selection.
- Switches update straight away and roll back if the save fails. A status line confirms
  ("Ghee rice is not available now.", "3 items marked available.").

## POS

- A not-available tile shows "Not available", is disabled, and is skipped by search + Enter.
- If the server answers `item_unavailable` (the menu was stale), the POS greys that tile locally
  and shows the message.

## Out of this slice

- An optional reason (Sold out / No stock / Not today) shown next to "Not available"
- Cashier / waiter switching items off from the POS (needs its own capability)
- Auto "available again" at day close
- Per variant (e.g. Full off, Half still on)
- Tag on the public shop page (`shop-page.md`)
- Per-branch availability
