# Kitchen notes (preset + free text) — MeelMate ERP V2

"Less spicy", "No onion", "No ice", "Parcel": one tap in the POS instead of shouting at the
kitchen. Notes print on the KOT and show on the KDS. Phase 3 #1 ("Run the floor"), slice 4.

Plan modules: `catalog.menu` (presets) / `billing.pos` (line note on a ticket; it also shows on
the kitchen screen when `orders.kds` is on). Depends on Catalog, Orders,
Print jobs. Modifiers (`modifiers.md`) stay the structured, priced choices; notes are free text.

## Preset model

```
KitchenNote {                 # TenantAwareModel, catalog app
  id: UUID
  text: string                # "Less spicy" — unique per tenant (case-insensitive), max 30
  category_ids: UUID[]        # [] = offered on every item; else only items in these categories
  sort_order: int
  is_active: bool
}
```

Limits: ≤ 40 active presets per shop. Soft delete; re-adding the same text reactivates it.

### API
Writes owner/manager (`Cap.CATALOG_WRITE`, same as menu), audited `catalog.kitchen_note.*`.
Reads: `Cap.MENU_READ` (POS, KDS, admin).

- `GET  /api/v1/catalog/kitchen-notes/` — active, sort_order then text; `?include_inactive=1` (admin)
- `POST /api/v1/catalog/kitchen-notes/` — `{ text, category_ids?, sort_order? }` → 201
- `PATCH /api/v1/catalog/kitchen-notes/<id>/` — text / category_ids / sort_order / is_active
- `DELETE /api/v1/catalog/kitchen-notes/<id>/` — soft-deactivate (200, the preset with `is_active: false`)

Unknown / other-tenant `category_ids` → 400.

Row shape: `{ id, tenant_id, text, category_ids, sort_order, is_active, created_at, updated_at }`.
`category_ids` lists the linked categories in category display order (sort_order, name).

Rules (as built):
- `text` is trimmed and inner whitespace collapsed before the 30-char check. Blank → 400.
- `sort_order` omitted on POST → after the shop's active presets (max + 1). `0..1000000`.
- `category_ids`: duplicates dropped; any category of this shop (active or not); other-shop and
  unknown ids are both reported as `Unknown category id(s): …` (nothing leaks). ≤ 200 ids.
- Re-adding the text of a removed preset (any case) reactivates **the same row** (same id) with the
  posted text casing, `category_ids` (omitted → `[]` = all items) and `sort_order`; audit
  `reactivated: true`. An active preset with that text → 400 `… already exists`.
- PATCH renaming onto another preset's text → 400 (a removed one says to add it again to restore).
- The 40 cap counts active presets; create, re-add and `PATCH is_active: true` are refused at 40.
  Concurrent writes of one shop serialise on a `FOR NO KEY UPDATE` lock of the tenant row.
- Errors: 400 `validation_error` (message for staff), 404 `not_found` (other shop's id),
  403 `role_forbidden` for cashier / waiter / kitchen writes.

## Line note

- `OrderLine.kitchen_note` max length for new notes goes from **40 → 80** characters (DB column is
  already 255). Server trims whitespace, collapses runs of spaces, and cuts at 80.
- `POST /api/v1/orders/<id>/lines/` already accepts `kitchen_note` (now ≤ 80). Longer notes are
  cut, not refused (offline replays); only raw input over 255 chars (the column) → 400.
- New `POST /api/v1/orders/lines/<id>/note/` `{ kitchen_note }` — edit the note on a **pending**
  line only (not yet sent). A fired line → 400 "Already sent to the kitchen — tell the kitchen or
  void and re-add." Void / closed order → 400. `Cap.ORDERS_WRITE`; `@idempotent`; queued offline
  like other pending-line edits (kind `order.line_note`). Not audited (no money / kitchen effect).
  - `""` clears the note; same normalisation + 80 cut as add-line. Response: the whole order
    (`OrderSerializer`), like the other line edits.
  - Errors: 400 `validation_error` — fired (message above), `This item is void.`,
    `ORD-0042 is cancelled|billed|merged — the note can't be changed.`, missing `kitchen_note`;
    404 `not_found` (other shop's line); 403 `role_forbidden` (kitchen role).
  - A line merged onto another ticket is followed (same lock as the other line edits).
  - The legacy `/sync/transactions/` ledger takes any `kind` string; nothing to register there.
- The POS builds the note as `preset1, preset2 · free text` (presets in tap order, then the
  free text), e.g. `Less spicy, No onion · for kid`.

## Kitchen

- KOT payload `lines[].kitchen_note` up to 80 chars (was 40). Agent **0.5.0** prints up to 80,
  wrapped (`> Less spicy, No onion · for kid`); older agents cut at 40. The printer is ASCII, so
  `·` prints as `-` (`  > Less spicy, No onion - for kid`); the note uses the item line size
  (`big_items`), after the modifiers.
- KDS: note shown under the item (already rendered) — make it visually distinct from modifiers
  (e.g. italic with a note icon) and readable at a distance.
- ADD-ON / CANCEL KOTs carry the note as today (≤ 80). **Table move slips (`kot_move`) now carry
  it too** (`lines[].kitchen_note`, as built 2026-10-17 — before this slice they did not); agent
  0.5.0 prints it under the moved line. `kot_move` only goes to agents ≥ 0.5.0, so no older agent
  sees the new key.

## Admin UI

`/admin/menu` → **Kitchen notes** tab: list presets with their category scope, add / edit / remove
/ restore, choose categories (none = all items), reorder via sort_order.

## POS UI

- Add-item sheet: a **Kitchen note** section under modifiers: preset chips for this item's
  category (multi-select toggle, tap order kept) + a free-text field (placeholder "Note for the
  kitchen"), live preview of the combined note and a character counter (80). Sent as
  `kitchen_note` on every line added from the sheet (all sizes).
- Ticket line: note shown under the name/modifiers (`> Less spicy, No onion`). Pending lines get
  an edit action (same chips + text) → `POST /orders/lines/<id>/note/`; fired lines show the note
  read-only.
- Works offline (presets cached with the menu fetch; note edits go through the outbox).

## Demo seed

`bootstrap_pos_demo` (idempotent): Less spicy, Extra spicy, No onion, No coconut, Parcel (all
items); No ice, Less sugar (Beverages + Desserts).

## Backend (as built, 2026-10-17)

- Models `catalog.KitchenNote` + through `catalog.KitchenNoteCategory` (both `TenantAwareModel`;
  unique `(tenant, lower(text))` and `(note, category)`); migration `catalog.0008_kitchen_notes`.
  Constants `KITCHEN_NOTE_TEXT_MAX = 30`, `KITCHEN_NOTE_MAX_ACTIVE = 40` (`catalog/models.py`),
  `KITCHEN_NOTE_MAX = 80` (`orders/models.py`).
- Writes in `catalog/kitchen_note_services.py`; reads `selectors.list_kitchen_notes` /
  `get_kitchen_note` (category links prefetched: 2 queries for the list).
- Line note: `orders.services.normalize_kitchen_note` (add-line + note endpoint) and
  `set_line_kitchen_note`; KOT / move payloads via `printjobs.services._kot_note`.
- Demo seed: `core.demo_seed.seed_demo_kitchen_notes` (called by `bootstrap_pos_demo`; matches
  categories by slug, then by name case-insensitively; existing presets of the same text are
  left alone, even removed or re-scoped).
- Plan gating: none on these endpoints (same as modifiers / the other line edits) — the KOT is
  part of `billing.pos`, so a shop without the KDS module still prints notes.

## Out of this slice

- Notes on the whole order (KOT header note), per-station default notes
- Translated (Malayalam) note text on KOTs — comes with Malayalam raster KOTs
- Editing notes on fired lines with a re-print
