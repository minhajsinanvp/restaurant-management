# Takeaway tokens — MeelMate ERP V2

Counter shops hand the guest a number ("Token 23"), the kitchen cooks against it and staff call it
out. A short daily number per branch on every takeaway order: on the KOT, the KDS, the POS and the
bill. Phase 3 #1 ("Run the floor"), slice 6 — the pilot runs as a counter shop.

Feature key: `billing.pos` (always on). Depends on Orders, Day close (business date), Print jobs.

## Rules

- **Who gets one:** every takeaway order (`table` is null) gets `token_number` when it is created.
  Dine-in orders never do. An order that moves onto a table keeps its number (history) but the POS
  and prints stop showing it; it is not re-used.
- **Sequence:** per `(tenant, branch, business_date)`, starting at 1, +1 per token. Business date =
  `cashdesk.services.business_date_for(tenant, created_at)` (the same day-cut-off rule as day
  close), so a late-night shift doesn't reset at midnight. Gaps are fine (cancelled orders keep
  their number; tokens are not a fiscal series).
- **Wrap:** shop setting `token_max` (default 999; 0 = no wrap). After `token_max` the next token
  is 1 again the same day.
- **Setting:** `Tenant.tokens_enabled` (default **true**; `/tenant/settings/`, owner/manager).
  Off → new takeaway orders get no token (existing ones keep theirs).
- **Offline:** an order created offline gets its token when the server creates it (on sync); until
  then the floor's queued-offline tile shows "Token on sync" (an offline takeaway has no ticket page
  until it syncs). Replays with the same `client_uuid` return the same order and
  number (no second token).
- **Concurrency:** `TokenSequence(tenant, branch, business_date) { last_value }` row, read with
  `select_for_update`, created in a savepoint (like `DocumentSequence`).
- **Given back** (2026-10-29, quick-bill.md § Leaving an empty bill): a takeaway removed as
  never used (no KOT, print or payment; nobody saw the number) gives its token back
  (`orders.empty_orders.give_back_token`: `last_value = token − 1`, so the next takeaway gets the
  same number) only when it is **still the newest** token of **today's** business date. If a later
  token is already out, or the order is from an older day, the number is skipped (the next guest
  never gets 2 after 3). A cancelled order keeps its number, as before.

## Fields

```
Order {
  ...
  token_number: int | null          # takeaway only
  token_business_date: date | null  # the day the number belongs to
  token_label: string               # API convenience: "Token 23" or "" (dine-in / tokens off / moved to a table)
}

Tenant / GET|PATCH /tenant/settings/ {
  tokens_enabled: bool              # default true
  token_max: int                    # default 999, 0 = no wrap, else 9..9999
}
```

`table_label` is unchanged ("Takeaway" or the custom label like "Parcel · Ali"); the token is
shown next to it, not instead of it.

## API

- `POST /api/v1/orders/` (takeaway) assigns the token; the response carries `token_number`,
  `token_label`. Order list/detail and the KDS queue return them.
- `GET /api/v1/orders/?token=23` — today's (current business date, this branch) active order with
  that token, for "who has 23?" at the counter.
- No endpoint to change a token (keeps the call-out honest).

## Kitchen & print

- KOT payload gains `token_number` (int | null) and `token_label`. Agent **0.5.0** (unreleased)
  prints `TOKEN 23` in double size at the top of every KOT / ADD-ON / CANCEL / move slip that has
  one. Older agents ignore it (they still print "TAKEAWAY").
- KDS: takeaway cards show the token as the card title in large type ("23", small "Token" label),
  with the order number secondary.
- Bill: receipt payload gains `token_number` / `token_label`; the web receipt and the thermal bill
  print a large `TOKEN 23` block under the header (the guest keeps the bill to collect).

## Backend (as built, 2026-10-17)

- `apps/orders/tokens.py` (`lock_token_sequence`, `take_token`, `allocate_token`,
  `next_token_value`, `token_business_date`); model `orders.TokenSequence`; migrations
  `core.0019_tenant_tokens` (`tokens_enabled` db_default true, `token_max` db_default 999 +
  check constraint 0 | 9..9999) and `orders.0012_order_tokens` (nullable columns, no backfill,
  partial index for `?token=`).
- `create_order` locks the branch's counter **before** the order number is computed, so takeaway
  creates on one branch run one at a time (also no duplicate `ORD-` numbers between them). After
  the lock a `client_uuid` is re-checked, so concurrent replays of one ticket return the same order
  and burn no token. The business date is taken from the create instant (`timezone.now()` in the
  same transaction that stamps `created_at`).
- `Order.token_label` / `Order.shows_token` are model properties (token and no table). The order
  JSON also carries `token_business_date`.
- `?token=N`: digits only, ≥ 1, else 400 `validation_error`. It still finds an order shifted onto a
  table (it keeps its number; its `token_label` is ""). Combines with the other list filters and is
  never capped.
- Print and receipt payloads always carry both keys; `token_number` is null and `token_label` ""
  unless the order is takeaway at that moment (`printjobs.services.token_payload`). A move slip
  uses the order the lines are on now (move lines from a table onto a takeaway ticket → that
  ticket's token; a shift onto a table → none).
- `PATCH /tenant/settings/`: `tokens_enabled` must be a JSON boolean; `token_max` a JSON integer or
  a string of digits (never a boolean), 0 or 9..9999 → else 400 with `details.token_max`. Changes
  are audited `tenant.settings.update` with the other switches. `GET /tenant/me/` carries both.

## POS UI

- Takeaway ticket header: large "Token 23" badge next to the order number. The floor's queued
  offline tile shows "Token on sync".
- Floor takeaway strip: tiles lead with the token ("#23 · ORD-0091").
- Search/jump: typing a number in the floor's takeaway strip filter (or `?token=`) finds that
  token's open ticket.
- Admin shop settings (Shop profile → "Parcel orders"/counter panel): "Token numbers" toggle +
  "Restart after" (`token_max`).

## Out of this slice

- Customer-facing "now serving" display / ready board, SMS or WhatsApp "your order is ready"
- Separate token series per counter/terminal
- Token on dine-in orders

## Parcel contact (2026-11-15)

Asked by a shop: parcel customers leave the counter and wait outside, and a token alone can't
reach them. Staff type the customer's name and phone on a takeaway order so they can call when it
is ready. All shops, no switch; both fields optional.

```
Order {
  ...
  parcel_name: string     # "" or up to 64 chars, spaces squeezed
  parcel_phone: string    # "" or 5..15 digits, may keep a leading "+" and spaces / "-" between digit groups
}
UnpaidBill { ..., parcel_name: string, parcel_phone: string }        # from the bill's order
POS open order (GET /orders/open/) and Admin open orders rows: same two keys.
```

- **Set:** `POST /orders/` and `POST /orders/quick-sale/` take optional `parcel_name`,
  `parcel_phone` (saved on a NEW order only; a `client_uuid` replay changes nothing).
  `POST /orders/<id>/contact/ { parcel_name, parcel_phone }` sets or clears both (send "" to
  clear) on an order that is still open or whose bill is still open (pay later). A paid /
  cancelled / merged order → 409 `order_closed`. Floor roles, same as the Parcel chip. Audited
  `order.contact.update` with `has_name` / `has_phone` only (the phone is personal data, it is
  never copied into the audit log).
- **Bad phone** → 400 `validation_error`, `details.parcel_phone: ["Enter a phone number (5 to 15
  digits)."]`. Name over 64 → `details.parcel_name`.
- **Print:** `printjobs.services.token_payload` (KOT, ADD-ON, CANCEL, move slips) and the receipt
  payload carry `parcel_name` / `parcel_phone` from the order, whatever its table (a takeaway moved
  to a table keeps them). The print app prints one bold line `Rahul · 98470 12345` right under the
  `TOKEN 23` block (or at the token's place when there is no token). Older print apps ignore the
  keys. The web receipt does the same.
- **Not in:** reports, CSV exports, order history search. The GST buyer box (`Invoice.buyer_*`)
  stays separate.
- **POS UI:** Counter shows a Name / Phone row under Eat here · Takeaway while Takeaway is on (a
  parked new bill keeps it); the ticket's takeaway header has a "Customer" button that opens the
  same two fields. Unpaid bills and Open orders show `Name · phone` with the phone as a `tel:` link
  and a search box (name, phone digits or token).
