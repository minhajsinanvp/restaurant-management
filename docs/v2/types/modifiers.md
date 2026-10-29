# Modifiers / add-ons — MeelMate ERP V2

Priced or free choices on a menu item: "Extra cheese +20", "Spice level: Mild / Medium / Hot",
"No onion". Chosen in the POS when the item is added, printed on the KOT, shown on the KDS,
carried onto the bill. Phase 3 #1 ("Run the floor"), slice 1.

Plan module: `catalog.menu` (same as the menu; plan-modules.md). Depends on Catalog, Orders, Billing,
Print jobs.

## Model

A **group** is reusable across items (one "Add-ons" group on every dosa). Items opt in to groups
through a link row that carries the display order.

```
ModifierGroup {
  id: UUID
  tenant_id: UUID
  name: string              # "Spice level" — unique per tenant (case-insensitive), max 64
  min_select: int           # 0 = optional; ≥1 = required (POS must pick at least this many)
  max_select: int           # ≥1 and ≥ min_select; 1 = single choice (radio)
  is_active: bool
  sort_order: int
  options: ModifierOption[] # active only, unless ?include_inactive=1 (admin)
  created_at / updated_at
}

ModifierOption {
  id: UUID
  tenant_id: UUID
  group_id: UUID
  name: string              # "Extra cheese" — unique per group (case-insensitive), max 64.
                            # Printed alone on the KOT, so name it so the kitchen understands it
                            # without the group ("Mild spice", not "Mild").
  price: Decimal            # ≥ 0, added to the line's unit price; "0.00" = free choice
  is_active: bool
  sort_order: int
}

MenuItemModifierGroup {     # link; not exposed as its own resource
  item_id, group_id, sort_order   # unique (item, group)
}
```

Limits: `0 ≤ min_select ≤ max_select ≤ 20`, `max_select ≥ 1`, ≤ 30 options per group, ≤ 10 groups
per item. Delete is **soft** (`is_active=false`); re-adding the same name reactivates the row.
A group's `min_select` can't exceed its number of active options (400).

## Catalog API

Writes are owner/manager only (`roles.md` menu config, same as item price). Reads follow the
catalog list rules.

- `GET  /api/v1/catalog/modifier-groups/` — list with options. `?include_inactive=1` adds inactive
  groups and options (admin).
- `POST /api/v1/catalog/modifier-groups/` — `{ name, min_select?, max_select?, sort_order?, options?: [{ name, price, sort_order? }] }`
  (defaults `min_select=0`, `max_select=1`)
- `PATCH /api/v1/catalog/modifier-groups/<id>/` — name / min_select / max_select / sort_order / is_active
- `DELETE /api/v1/catalog/modifier-groups/<id>/` — soft-deactivate (items keep the link; inactive
  groups are hidden from the POS and not validated)
- `POST /api/v1/catalog/modifier-groups/<id>/options/` — `{ name, price, sort_order? }`
- `PATCH /api/v1/catalog/modifier-options/<id>/` — name / price / sort_order / is_active
- `DELETE /api/v1/catalog/modifier-options/<id>/` — soft-deactivate
- `PUT  /api/v1/catalog/items/<id>/modifier-groups/` — `{ group_ids: UUID[] }` replaces the item's
  groups; array order = display order. Unknown / other-tenant ids → 400.

Item list and detail (`GET /catalog/items/`, `/catalog/items/<id>/`) gain:

```
modifier_groups: Array<{
  id, name, min_select, max_select,
  options: Array<{ id, name, price }>   # active only, sort_order then name
}>                                      # active groups with ≥1 active option, link order; [] when none
modifier_group_ids: UUID[]              # EVERY linked group id, link order, incl. inactive groups and
                                        # groups with no active options; [] when none. The admin item
                                        # editor PUTs this list back so it never drops hidden links.
```

Option and group changes are audited like item price changes (`catalog.modifier.*`).

## Ordering

`POST /api/v1/orders/<id>/lines/` takes `modifier_option_ids?: UUID[]` (default `[]`).

Validation (400 `validation_error`, `message` names the group):
- every id is an active option of an active group linked to this item, same tenant
- no duplicate ids
- per group: `min_select ≤ picked ≤ max_select` — a required group with nothing picked →
  "Choose Spice level"; too many → "Pick at most 2 from Add-ons"
- items with no groups reject any id

`X-Offline-Replay` gets no leniency: an option deactivated while the POS was offline fails the
replay with a clear message (outbox holds that order's jobs, staff re-add the item).

On success the line stores a snapshot and its unit price includes the options:

```
OrderLine {
  ...
  unit_price: Decimal       # variant/base price + Σ option.price
  modifiers: Array<{ option_id, group_id, group_name, name, price }>   # [] when none; sorted by
                                                                      # group link order, then option sort
}
```

`name_snapshot` stays the item (+ variant) name; modifiers are never folded into it.
Quantity changes, seat moves, voids and split bills treat the line as one unit with its modifiers.

## Billing

- `create_invoice_from_order` bills each line at the **order line's snapshot** `unit_price`
  (as `orders.md` always said; it used to re-read the catalog price) and copies `modifiers`.
- `InvoiceLine.modifiers` — same snapshot shape; immutable once the invoice closes.
- Modifiers share the item's tax rate and HSN/SAC (restaurant service, 996331). No separate tax line.
- Receipt payload (`receipt.md`) `lines[]` gains `modifiers: Array<{ name, price }>` (price "0.00"
  for free ones). Web receipt and the thermal bill print each as an indented `+ Name` row, with the
  price when > 0. Line `unit_price` / amount already include them.
- Credit notes copy the line's `modifiers` for display.

## Kitchen

- KDS line payload gains `modifiers: string[]` (names, in snapshot order). Board shows them under
  the item, one per row, prominent enough to read across the kitchen.
- KOT payload (`print-jobs.md`) `lines[]` gains `modifiers: string[]` (names, each max 40 chars,
  max 12 per line). CANCEL KOTs include them so the kitchen knows which dish was cancelled.
- Print agent **≥ 0.5.0** prints each as `  + Name` under the item. Older agents ignore the field —
  a shop that sets up modifiers must run 0.5.0 (admin Printer page warns when any heartbeat
  reports an older version and the shop has active modifier groups).

## Admin UI

`/admin/menu`:
- **Modifiers** section: list groups (name, required/optional, "pick up to N", options with
  prices), create / edit / deactivate groups and options.
- Item edit: pick which groups apply (checkbox list, order = pick order).

## POS UI

- Tapping an item with modifier groups opens the add sheet with one section per group:
  single choice (`max_select = 1`) renders as radio chips, multi as toggle chips; price shown
  when > 0; required groups marked and the Add button disabled until satisfied, with the reason.
- Preview shows unit price incl. modifiers × qty.
- For multi-size items the chosen modifiers apply to every size added in that sheet.
- Ticket lines show modifiers under the name (`+ Extra cheese`). Same-item lines with different
  modifiers stay separate lines.

## Demo seed

`bootstrap_pos_demo` adds (idempotent) "Spice level" (required, pick 1: Mild spice / Medium spice /
Extra spicy, free) and "Add-ons" (optional, up to 3: Extra cheese 20, Egg 15, Extra chutney 0),
linked to a few demo items.

## Backend notes (2026-10-17)

Clarifications from the implementation; no change to the shapes above.

- Catalog write errors (limits, duplicate names, unknown/foreign `group_ids`, too many groups) →
  400 `validation_error`. Other-shop group/option/item ids → 404 `not_found`.
- `POST` / `PATCH` group responses list **active** options only (add `?include_inactive=1` to see
  all). Omitted option `sort_order` → payload order (inline) / after the last option (`POST …/options/`).
  Option `price` defaults to `0.00` when omitted.
- Re-adding an inactive group's name with an `options` list makes that list the group's active
  set (others deactivated); without `options` the old options stay as they were.
- Deactivating an option (or setting `min_select`) so active options < `min_select` → 400.
- `PUT …/modifier-groups/`: duplicate ids → 400; an inactive group can be linked (stays hidden).
- Audit actions: `catalog.modifier.group.create`, `.group.update` (PATCH + DELETE),
  `.option.create`, `.option.update` (PATCH + DELETE), `catalog.modifier.item_groups`.
- Add-line errors are `validation_error` with the message also in `details.modifier_option_ids`;
  other add-line errors stay `order_error`. Snapshot `price` is a 2-dp string.
- `CreditNoteLine.modifiers` stores the copy; credit note API/receipt lines and the refund
  "remaining" lines carry it (`credit-notes.md`). The thermal credit note prints it like the bill.
- Thermal bill/credit note print a priced option as `  + Extra cheese (20.00)` under the item name
  (the rate already includes it, so it never sits in the amount column).
- Migrations: `catalog.0007_modifiers`, `orders.0008`, `billing.0007`, `fiscal.0003`. The JSON
  columns have a DB default `[]`, so pre-deploy code can keep inserting during a rolling deploy.

## Out of this slice (next)

- Recipe/stock deduction per option (`ModifierOption` → stock item + qty)
- Preset kitchen notes (tap chips → `kitchen_note`) — shipped separately: `kitchen-notes.md`
- Option quantity (2× extra cheese), default-selected options, category-level group assignment
- Modifier sales report
- RN app (`meelmate-app`) support: items with a **required** group can't be added from the RN app
  until it sends `modifier_option_ids`
