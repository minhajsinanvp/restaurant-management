# Waiter rings — timed reminders on the waiter's phone

Asked 2026-10-31 (owner): the waiter's app rings after a set time so the waiter checks the table
or the parcel. Three rings, each **on / off with its own minutes, set by the superadmin per shop**:

| Ring | `kind` | Starts counting at | Says | Ends when |
|---|---|---|---|---|
| Food served? | `food` | the order's **last** kitchen send (dine-in) | "T5 · Food served?" | the waiter taps **Served** (or every sent dish is bumped to served) |
| Ask for more or close the bill | `table` | **Served** (dine-in) | "T5 · Ask for more or close the bill" | **Done**, the bill is closed, or a new send (→ `food` again) |
| Parcel check | `parcel` | the order's last kitchen send (takeaway, no table) | "Token 12 · Check the parcel" | the waiter taps **Given** (= Served) |

Owner's choices (2026-10-31):
1. The ring goes only to the **waiter who took the order** (`Order.taken_by`).
2. **Ring once**; on the ring the waiter taps the done button (Served / Done / Given) or picks
   **+5 / +10 / +15 min** (snooze). No tap → no second vibration (the ring stays on screen).
3. **Served** marks every sent dish of the order served, so it also leaves the kitchen screen.
4. A second send after Served starts the `food` ring again from that send.
5. Defaults when switched on: food **15** min, table **20** min, parcel **20** min. All **off** by default.
6. First slice: rings only **while the app is open** (it asks the server every minute). Rings on a
   locked phone (the phone's own alarm, no server push) come later.

Plan modules: everything here follows `billing.pos` like the other order endpoints. Counter quick
bills (`is_quick_bill`) never ring (the cashier hands those over at the counter).

## 1. Shop settings (superadmin) — `GET|PATCH /api/v1/ops/tenants/<id>/waiter-rings/`

`Tenant` gains (core.0039, `db_default` for rolling deploys):

```
ring_food_on: bool = false        ring_food_minutes: int = 15     # 1–180
ring_table_on: bool = false       ring_table_minutes: int = 20    # 1–180
ring_parcel_on: bool = false      ring_parcel_minutes: int = 20   # 1–180
```

- Platform superuser only (`IsPlatformSuperuser`); the shop doesn't see or change them.
- GET → the six fields. PATCH any subset: switches must be JSON booleans, minutes JSON integers
  1–180 (a bool is not an integer), else 400 `validation_error` naming the field; an empty body
  names `ring_food_on`. Audited `tenant.settings.update` (before / after / changed, changed keys
  only); nothing changed → no audit row.
- UI: Superadmin → shop → **Waiter rings** tab (three rows: switch + minutes, Save).

## 2. Order fields (orders.0017)

```
served_at: datetime | null         # the waiter tapped Served / Given, or every sent dish was bumped
                                   # to served on the kitchen screen. Read-only in Order JSON.
ring_quiet_until: datetime | null  # snooze: no ring before this time. Cleared by Served and a send.
ring_closed_at: datetime | null    # the waiter tapped Done; a ring due at or before this never comes back.
```

`Order` JSON adds `served_at` (ISO or null).

- `send_to_kitchen` clears `ring_quiet_until` (a new send starts a new `food` / `parcel` ring).
- `_refresh_order_status_from_lines`: when an active order turns `served` (every non-void line
  served) and `served_at` is empty or older than the last send, `served_at` = now. So a kitchen
  screen bump ends the `food` ring too.

## 3. Mark served — `POST /api/v1/orders/<id>/served/`

Body: none (`{}`). `Idempotency-Key` honoured like the other order changes.

- Floor roles (`orders.write`). Not for a cancelled or merged order → 400 `order_error`. A billed
  takeaway is fine (pay first, hand over later); a billed table order is too (no effect on rings).
- Every non-void line in `preparing` / `ready` → `served` (`pending` lines are left: not sent).
  `ready_at` is **not** set by this tap (it is the kitchen's time, service-speed.md § 1).
- `served_at` = now, `ring_quiet_until` = null; the order status is refreshed from its lines.
- No order sent to the kitchen yet → 400 `order_error` "Nothing was sent to the kitchen yet."
- → 200 `Order`.

## 4. Snooze / done — `POST /api/v1/orders/<id>/ring/`

Body: `{ "snooze_minutes": 5 }` (integer 1–60) **or** `{ "done": true }`.

- Floor roles (`orders.write`). `snooze_minutes` → `ring_quiet_until` = now + minutes. `done` →
  `ring_closed_at` = now. Anything else → 400 `validation_error`.
- → 200 `{ order_id, ring_quiet_until, ring_closed_at }`.

## 5. My rings now — `GET /api/v1/orders/rings/`

The signed-in user's due rings. The app asks every **60 s** while it is open (every 5 min while the
shop has all three off).

```
RingFeed {
  enabled: bool                       # any of the three on
  check_every_s: int                  # 60 when enabled, else 300
  settings: {
    food:   { on: bool, minutes: int },
    table:  { on: bool, minutes: int },
    parcel: { on: bool, minutes: int },
  }
  rings: Ring[]                       # oldest due first
}
Ring {
  key: string                         # "<order_id>:<kind>:<due_at>" — the app vibrates once per key
  order_id, number,                   # "ORD-0042"
  kind: "food" | "table" | "parcel",
  table_id: uuid | null, table_label: string, token_label: string,
  since: datetime,                    # last send (food / parcel) or served_at (table)
  due_at: datetime,                   # since + the ring's minutes
  minutes: int,
  items: int,                         # non-void lines on the order
}
```

Which orders: `taken_by` = the user, not a quick bill, made in the last 24 h. A ring is due when:

1. **Dine-in** (has a table), order active (`open` / `in_kitchen` / `ready` / `served`), something was
   sent: `served_at` empty or older than the last send → `food` (if on), else → `table` (if on).
2. **Takeaway** (no table), order active **or billed**, something was sent, `served_at` empty or older
   than the last send → `parcel` (if on).
3. `now ≥ due_at`, `since` within the last 6 h (an order forgotten for hours stops ringing),
   `ring_closed_at` empty or before `due_at`, and `ring_quiet_until` empty or passed.
