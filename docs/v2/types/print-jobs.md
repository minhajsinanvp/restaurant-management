# Print jobs — MeelMate ERP V2

Queue for cafe **print agent** (runs on cafe PC). Web POS never talks to USB/BT.

Feature key: `hardware.print` (agent/device APIs). Enqueue from billing/orders even before agent exists.

## PrintJob

```
PrintJobKind = "bill" | "kot" | "credit_note" | "z_report" | "drawer_kick" | "kot_move" | "expense_voucher"
# kot_move: table-moves.md, agents ≥ 0.5.0 only; expense_voucher: expenses.md, agents ≥ 1.2.8 only
PrintJobStatus = "pending" | "printing" | "printed" | "failed" | "cancelled"

PrintJob {
  id: UUID
  tenant_id: UUID
  kind: PrintJobKind
  status: PrintJobStatus
  payload: object              # see per-kind payloads below
  invoice_id: UUID | null
  order_id: UUID | null
  client_uuid: UUID | null     # idempotency
  device_label: string         # agent fills which printer
  error_message: string
  printed_at: datetime | null
  queued_at: datetime          # eligibility clock; reset on manual retry
  station: UUID | null         # PrintStation this job routes to (null = unrouted, see Routing)
  station_code: string         # "" when unrouted
  station_name: string         # "" when unrouted
  claimed_at: datetime | null  # when an agent poll took the job (pending → printing)
  claimed_by: string           # agent_id that took it ("" for agents < 0.4.0)
  created_at / updated_at
}
```

### Claim on poll (exactly one printer per job)

The agent poll **claims** what it returns: each job moves `pending → printing` with
`claimed_at` / `claimed_by`, under `SELECT … FOR UPDATE SKIP LOCKED`. Two agents never get
the same job, and a payload the server rewrites later (see receipt original, below) never
races an agent that already holds the old copy. Agents ≥ 0.3.0 already ack `printing`
first, so this needs no agent change.

### Poll shortcut (2026-10-31)

Print apps ≥ 1.2.2 poll every second, and nearly every answer is "nothing". A full poll is
~10 queries (3 writes) on the 1-CPU droplet, so an **idle shop answers a known app from the
cache** (Redis in production), with no database work beyond the middleware's tenant / branch
lookup and the token check:

- **Stamp** `mm:pj:stamp:<tenant>`: changes whenever a job is saved as `pending` (new job,
  retry) via a `post_save` signal (`apps/printjobs/signals.py`), and again on commit.
  Queryset `.update()` sends no signal, so code that makes jobs pending that way must call
  `bump_poll_stamp(tenant_id)` itself.
- **Idle** `mm:pj:idle:<tenant>`: a full poll (with `agent_id`) that claimed nothing and leaves
  **no pending job in the whole shop** stores the stamp it read *before* polling.
- **Shortcut:** idle == stamp **and** this `agent_id` ran a full poll in the last
  `POLL_RECHECK_SECONDS` (15 s) → `200 data: []`, nothing written. Routing and printer-map
  changes cannot matter while nothing is pending.
- Each app still runs a full poll at least every 15 s, so `last_poll_at` stays well inside
  `ONLINE_WINDOW_SECONDS` (45 s) for online state and served stations.
- No `agent_id` (legacy catch-all), printers switched off, or the cache unreachable →
  always the full poll. A job that becomes pending ends the shortcut for every app at once.
- Stale-job expiry runs on every full poll (claim), the pre-bill "on its way" check and print
  on request. **2026-12-03 (call audit):** the two hot reads, the heartbeat and the staff list
  (`GET /print-jobs/?order=…`, the POS "printed?" check every 1.5 s), sweep at most once every
  `SWEEP_EVERY_SECONDS` (2 s) per shop: `expire_stale_print_jobs_now_and_then` takes the Redis
  key `mm:pj:sweep:<tenant>` with `cache.add` and skips when it is taken; cache down → sweep.
  A slip can turn "not printed" up to 2 s after its timeout (timeouts are ≥ 5 s).

#### Idle answer before the shop lookup (2026-12-12, call audit round 1, deploy B)

The shortcut above still paid the middleware's shop + branch lookup and the token lookup
(3 queries, once a second per print app). `PrintAgentIdlePollMiddleware`
(`apps/printjobs/middleware.py`, just before `TenantMiddleware`) now answers it with
**no database query**:

- Only `GET /api/v1/print-jobs/` with `Authorization: PrintAgent <token>`, an `agent_id`,
  no `status` or `status=pending`, and no `order`.
- **Known token** `mm:pj:agauth:<slug>` = `{t: tenant_id, h: sha256(token)}`, kept 10 min and
  written by every full agent poll that passed the normal token + shop-status checks. The slug
  is the Host subdomain, else `X-Tenant-Slug` (same rule as `TenantMiddleware`). The raw token
  is never stored.
- Token hash matches (constant-time) **and** `poll_nothing_waiting` (idle stamp + this app's
  full poll in the last 15 s) → `200 {ok, data: [], meta.request_id}`. Anything else (wrong or
  unknown token, job waiting, cache down, any error) → the normal path, which answers as before
  (401 / 403 / jobs).
- **Any save of the shop** (`Tenant` post_save / post_delete: new token, suspend, plan or module
  change) deletes `mm:pj:agauth:<slug>`, so the next poll is a full one.
- It only ever answers "nothing": it never returns a job or shop data.

Every agent endpoint (poll, ack, heartbeat, log): when the request's shop (from Host /
`X-Tenant-Slug`) already holds the token, `PrintAgentTokenAuthentication` uses it
(`hmac.compare_digest`) instead of looking the shop up again by token (−1 query). Other tokens
→ the token lookup as before (401 / mismatch).

#### Lighter heartbeat (2026-12-12, deploy B)

Same reply, fewer queries (19 → ~8 for one printer): the printer row is read once and saved
with only the changed fields plus `last_seen` / `updated_at` (no `update_or_create` savepoint,
the "managed shop" check only when a new printer registers), its stations are loaded once and
shared by the reply, `prints` and `setup` (`AgentExtras.prints_labels` = `agent_prints_labels`).
A test compares the reply field by field with the old builder.

### Timeout / no backlog dump

```
Tenant.print_job_timeout_seconds: int  # default 5 (was 15 until 2026-10-30); Superadmin can change (5–600)
```

2026-10-30: default **5 s** (migration `core.0034` moved every shop still on 15 to 5; a value
support set on purpose stays). A slip no print app took within 5 s fails and never prints late;
the cashier reprints (Counter stamp **NOT PRINTED**, quick-bill.md § Pre-bill slip). Print app
1.2.4 also fails a job at once while its printer is offline (print-agent.md § Offline printer).

- Pending jobs older than `queued_at + timeout` auto-**fail** (`Timed out after Ns waiting for printer`).
  2026-10-30: the message ends with the **printer pill's reason** in brackets when it is known
  (`timeout_reason()`, the pill's rule over the shop's apps that print — `prints_nothing` left
  out): `(no print app)` none set up · `(print app offline)` none running · `(printer offline)` or
  `(printer offline: <printer_error>)` a running app cannot reach its printer; nothing added when
  the apps look fine. Example: `Timed out after 5s waiting for printer (printer offline: Bluetooth
  link down)`. The POS stamp turns it into two words (quick-bill.md § Pre-bill slip).
- Claimed (`printing`) jobs fail after `claimed_at + max(timeout, 120 s)` (the agent has the
  job in hand; failing it at 5 s would invite a second print). Unclaimed legacy `printing`
  rows keep the old `queued_at + timeout` rule.
- Agent `GET …/print-jobs/?status=pending` only returns **still-eligible** pending jobs (expire runs first).
- When the printer comes back online, timed-out slips are **not** reprinted automatically.
- Shop Admin → Printer: Failed (retry one / selected / all) + Completed; timeout setting.

### BILL payload

Same shape as receipt (`docs/v2/types/receipt.md`) — agent maps to ESC/POS.

**Receipt original vs agent job** (receipt.md). An agent BILL job built at close carries
`is_duplicate: false` (the "original job"). It blocks the browser original only while an
agent holds or printed it: status `printed`, `printing`, or `failed` with `claimed_at` still
set (claimed, then timed out without an ack — the slip may have printed). A `pending` or
unclaimed `failed` job does **not** block: `POST …/receipt/print/` claims the original and,
under the same lock, rewrites those jobs' payload to `is_duplicate: true`, so a late agent
print or a staff retry prints DUPLICATE. An agent `failed` ack clears `claimed_at` (the
agent says it did not print). Retrying a claimed-then-timed-out original also demotes it to
DUPLICATE. Net: at most one original is ever issued.

**Pre-bill job** (quick-bill.md "Print bill · pay later", 2026-10-24). A BILL job for an
**open** bill: payload = `build_receipt` of the open bill (`document_title` PRE-BILL,
`is_provisional: true`, `upi_qr`). It is linked to the **order only** (`invoice_id` null), so
it never counts as the bill's original and the tax invoice printed at close is still the
ORIGINAL. The payload adds `invoice_id` (the open bill, 2026-10-29) so the app's `printed` ack
sets that bill's pre-bill marker (quick-bill.md § Printing when a bill is paid); queueing alone
never marks it. As a second guard, a payload with `is_provisional: true` never holds the original
(`_holds_original`), is never rewritten to DUPLICATE by an original claim or a retry, and
never gets `copies`; superadmin's `pre_bill` copies queue that many identical jobs instead
(§ Copies).

### KOT payload

```
{
  order_number: string
  table_label: string                 # "Takeaway" when no table
  token_number: int | null            # takeaway token while the order has no table (takeaway-tokens.md)
  token_label: string                 # "Token 23" | "" — agent ≥ 0.5.0 prints TOKEN 23 at the top
  kot_type: "new" | "addon" | "cancel"  # addon = order already went to the kitchen
  is_addon: bool                      # kot_type == "addon"
  kot_seq: int                        # 1, 2, 3 … per order (all KOTs incl. cancel)
  sent_at: ISO datetime, sent_at_local: "07:45 PM"   # tenant TZ
  reason: string                      # cancel only (void / cancel reason)
  lines: Array<{ name, quantity ("2", normalised), seat, kitchen_note (max 80; agents < 0.5.0 cut at 40 — kitchen-notes.md), modifiers: string[] (max 12 × 40; agent ≥ 0.5.0 prints them — modifiers.md), cancelled: bool }>
}
```

- `send_to_kitchen` → `new` for the first send, `addon` when earlier lines were fired
  (or an earlier non-cancel KOT exists).
- Voiding a fired line (`preparing|ready|served`) → `cancel` KOT with that line.
  Cancelling an order → one `cancel` KOT with its fired lines. Pending lines never print.
- All gated by `Tenant.print_kot_on_send`. Older payloads (no `kot_type`) print as a plain KOT.
- **Per station** (Routing below): one KOT job per station with only that station's lines.
  ADD-ON and CANCEL slips split the same way. `kot_seq` counts per (order, station), and
  `kot_type` auto is per station (`addon` only when that station already got a non-cancel
  KOT, or holds earlier fired lines of this order). With no stations it is per order, as before.
- Extra keys: `station_code`, `station_name` (`""` when the shop has no stations).
- Supplier printer copy (§ Supplier printer): every line of the send on one slip, `supplier: true`.
- Not yet: reduced quantity on a fired line (partial void) does not print a cancel KOT.

### KOT_MOVE payload (table-moves.md)

```
{
  order_number: string                 # the ticket the kitchen is cooking from
  from_table: string, to_table: string # labels ("T3" → "T5", "T4+T3" → "T6", "Takeaway" → "T5")
  token_number: int | null, token_label: string  # token of the ticket the lines are on now,
                                       # only while it has no table (takeaway-tokens.md)
  sent_at: ISO datetime, sent_at_local: "07:45 PM"
  station_code: string, station_name: string   # "" when the shop has no stations
  lines: Array<{ name, quantity ("2"), seat, kitchen_note (max 80 — kitchen-notes.md), modifiers: string[] (max 12 × 40) }>
  to_order_number?: string             # move lines: the ticket the lines landed on
}
```

- Shift (`move-table`) and move lines whose table label changes, for moved lines still to deliver
  (`preparing` / `ready`); one job per station (KOT routing). Merge prints nothing.
- Gated by `Tenant.print_kot_on_send`. `order_id` = the order the lines are on now.
- **Only claimed by agents that list `kot_move` in `kinds=`** (agent ≥ 0.5.0). Agents without
  `kinds=` (< 0.4.0) or 0.4.x (`kinds=bill,kot,credit_note,z_report[,drawer_kick]`) never get it:
  an older agent would print an unknown `kot_type` as a NEW KOT and the kitchen would cook it again.

### CREDIT_NOTE payload

`fiscal.receipt.build_credit_note_receipt(note)` (credit-notes.md) plus
`issued_at_local`, `timezone`, `shop_name`. Enqueued when a note is issued (not on
idempotent replay) and on `POST credit-notes/<id>/reprint/` (`is_duplicate: true`).
Gated by `Tenant.print_bill_on_close`. `invoice_id` = the original bill.

### DRAWER_KICK payload

```
{
  reason: "cash_payment" | "no_sale"
  pin: 0 | 1                  # 0 = drawer pin 2, 1 = pin 5 (ESC p m)
  pulse_on_ms: 100, pulse_off_ms: 500   # agent sends ESC p m t1 t2 with t = ms / 2
  invoice_number: string      # cash_payment only ("" for no_sale)
  amount: "250.00"            # cash_payment only
  note: string                # no_sale reason
  by: string                  # staff display name
  at_local: "07:45 PM"
}
```

No paper: the agent only pulses the drawer (no cut). Never returned to agents older than
0.4.0 (they would print "Unknown job kind"): the poll only includes `drawer_kick` when the
agent lists it in `kinds=`.

- Auto: a **live** cash payment (`POST billing/invoices/<id>/payments/`, method `cash`, not an
  idempotent replay) enqueues one when the bill's branch has `cash_drawer_enabled`.
  `client_uuid` = uuid5(payment id), so it is never doubled. A request with header
  `X-Offline-Replay: 1` (outbox replay) does not kick — the drawer must not pop open
  minutes later with nobody at the till.
- Manual "no sale": `POST /print-jobs/drawer/open/` (below).

### Z_REPORT payload

The immutable `ZReport.snapshot` (day-close.md) plus
`local_times { opened_at, period_end, closed_at, generated_at }` (tenant TZ, printer-ready).
Enqueued by `POST cashdesk/sessions/current/close/`. Gated by `Tenant.print_bill_on_close`.

**Expenses on paper (2026-11-15):** print apps ≤ 1.2.7 know no expenses line, so the job payload
(`printjobs.services.z_paper_payload`, never the stored snapshot) folds cash expenses into the
pay-out lines they print: `cash.pay_outs` = pay-outs + `cash.expenses_cash`, one extra
`cash_movements` row `{kind: "pay_out", amount, reason: "Expense V-0007 Chicken", by, at}` per cash
expense, and `cash.pay_outs_include_expenses: true`. Opening + sales + tips + pay-ins − pay-outs −
refunds = expected on every print app version.

### EXPENSE_VOUCHER payload (expenses.md § Voucher slip, 2026-11-15)

The voucher object of expenses.md (`doc: "expense_voucher"`, `title`, `shop_name`, `address`,
`number`, `date_local`, `type`, `staff_name`, `salary_month`, `paid_to`, `note`, `method`,
`amount`, `currency_code`, `given_by`, `cancelled`, `cancel_reason`, `is_copy`, `rows[]`,
`footer[]`). Routed like a bill (the branch's Bills station), one copy (not in `COPY_KINDS`),
`client_uuid` = uuid5 of the entry so a save prints once.

- **Never in `LEGACY_AGENT_KINDS`**: only an app that lists `expense_voucher` in `kinds=` claims it.
- **Version gate** `EXPENSE_VOUCHER_AGENT_VERSION = (1, 2, 8)`
  (`printjobs.services.expense_voucher_route`): the job is created only when Printers is on and at
  least one print app that would take the branch's bills (`bill_printer_agents`: the apps serving
  the Bills station, else, unmanaged, the catch-all apps) reports `agent_version ≥ 1.2.8`.
  Otherwise no job, and the web prints the voucher in the browser (`reason` `printers_off` |
  `no_bill_printer` | `print_app_too_old`).
- **Print app follow-up (1.2.8, not built):** `render.build_expense_voucher` in `BUILDERS` (layout in
  expenses.md) and `"expense_voucher"` in `config.job_kinds()`.

## PrintStation (kitchen / bar / receipt routing)

```
PrintStation {
  id: UUID
  branch_id: UUID, branch_name: string
  code: slug (≤32)            # unique per branch; immutable after create (categories point at it)
  name: string                # "Kitchen", "Bar", "Desserts", "Counter"
  is_default_kitchen: bool    # KOT lines with no station land here (one per branch)
  is_receipt: bool            # bills, credit notes, Z reports, drawer kicks (one per branch)
  is_supplier: bool           # copy of every KOT of the branch (§ Supplier printer); several per branch
  sort_order: int
  agent_ids: UUID[]           # agents assigned to it
}
```

Setting `is_default_kitchen` / `is_receipt` on one station clears it on the branch's others.
A station may be both (one counter printer for bills and unassigned KOTs).

`Category.print_station` / `MenuItem.print_station` hold a station **code** (catalog.md;
`""` = inherit). Codes, not ids, so one menu routes in every branch: a branch resolves the
code to its own station.

### Routing (enqueue)

| Job | Station |
|---|---|
| KOT line (new / add-on / cancel) | item `print_station` → category `print_station` → branch default kitchen → none |
| bill, credit note, Z report, drawer kick | branch receipt station → none |

Branch = order / invoice / Z report branch, else the shop's default branch. A code the branch
has no station for falls back the same way. A shop with no stations gets `station = null`
everywhere (exactly the old behaviour).

### Routing (poll)

Agent stations = admin-assigned stations if any, else the codes it declares (`stations=` on
the poll, `stations` in config; resolved in its `branch` when given, else any branch).

- Agent with `prints_nothing` (§ Printer map) → nothing.
- Agent **with** stations → only jobs for those stations.
- Agent **without** stations (incl. every agent < 0.4.0) → unrouted jobs plus jobs whose station
  no *live* station agent serves (one that polled with its `agent_id` in the last 45 s).
  A single-printer café therefore still gets everything; a counter agent next to a
  kitchen agent no longer double-prints KOTs; and if the kitchen PC drops off, its KOTs fall
  back to the catch-all agent instead of being lost.
- Unrouted jobs never go to station agents. If every agent has stations, set a receipt station
  (Admin → Printer warns about this).

## PrintAgent (presence / heartbeat)

```
PrintAgent {
  id: UUID
  tenant_id: UUID
  agent_id: slug
  device_label: string
  transport: string
  os_name: string
  agent_version: string
  printer_status: "online" | "offline" | "unknown"   # see "Printer status" below
  meta: object                       # agent ≥ 0.6.0 also: printer_name, printer_error, printer_checked_at, app
  last_seen: datetime | null
  last_poll_at: datetime | null      # last station-aware poll (agent ≥ 0.4.0)
  is_online: bool                    # the agent (app) is running: heartbeat or poll in the last 45 s
  printer_online: bool               # is_online && printer_status == "online"
  printer_error: string              # meta.printer_error (≤ 200 chars), "" when online/unknown
  station_ids: UUID[]                # admin-assigned (wins over declared)
  stations: [{ id, code, name, branch_id, is_receipt, is_default_kitchen }]   # effective stations (assigned, else declared; [] when prints_nothing)
  declared_stations: string[]        # codes from the agent config
  branch_code: string                # optional, from the agent config
  routing: "stations" | "all" | "none"   # "all" = catch-all (no stations); "none" = prints_nothing
  prints_nothing: bool               # superadmin ticked nothing (§ Printer map)
}
```

### Printer status (agent 0.6.0, 2026-10-17)

`is_online` only proves the **app** is running. From 0.6.0 the agent also checks the
**printer** itself and reports it in every heartbeat:

| `printer_status` | Meaning |
|---|---|
| `online` | Last check or last job reached the printer (BT link up / USB present / `:9100` open) |
| `offline` | Last check or last job could not reach it; `meta.printer_error` says why |
| `unknown` | Not checked yet (app just started, or printer not chosen) |

- The agent checks every `printer_check_seconds` (default 30) while idle, and after every job
  (printed → `online`, transport failure → `offline`). The heartbeat sends the latest value.
- Agents < 0.6.0 always send `online` (they never check), so `printer_online` for them means
  "agent up". Admin/POS show "Print app offline" when `is_online` is false, else
  "Printer offline" when `printer_status == "offline"`.
- Values are matched case-insensitively and trimmed (`normalize_printer_status`). Blank, null or
  missing is stored as `online` (back-compat); anything else, non-strings included, as `unknown`.
  The heartbeat is never rejected for this field.
- `meta` keys (0.6.0): `printer_name` (e.g. "BlueTooth Printer"), `printer_error`,
  `printer_checked_at` (ISO), `app` (`"mac"` for the menu-bar app, `"cli"` from Terminal).

## Branch print settings (cash drawer)

```
BranchPrintSettings { branch_id, branch_name, cash_drawer_enabled: bool (default false), drawer_pin: 0 | 1, routing_managed: bool }
```

## Tenant prefs (software)

```
Tenant.print_bill_on_close: bool        # default true — bills, credit notes, Z reports
Tenant.print_kot_on_send: bool          # default true — KOT new / add-on / cancel, KOT_MOVE
Tenant.print_job_timeout_seconds: int   # default 5 (§ Timeout)
```

Admin → Printer → **What prints** (2026-10-18) has a checkbox for each switch. KOTs off + bills
on = a **bills-only counter printer** (kitchen reads orders on the KDS). When KOTs are off and
the shop has no `orders.kds`, the page warns that the kitchen gets no tickets. Drawer kicks
ignore both switches (only the branch's `cash_drawer_enabled`).

## Shop print-agent token (developer / device)

Stable per-tenant secret. Ops: Superadmin → Printer (Confirm / Republish). See prior notes.

## Copies (2026-10-18)

```
Tenant.print_copies: { bill?, kot?, credit_note?, z_report?, pre_bill? }   # 1–3 each; {} = never set
```

- Set by **superadmin only**: `GET|PATCH /api/v1/ops/tenants/<id>/print-copies/`
  (`IsPlatformSuperuser`). Response `{ copies: { bill, kot, credit_note, z_report }, custom: bool }`
  (1 for anything unset; `custom` = saved at least once). PATCH any of the four keys, each a whole
  number 1–3; booleans, strings, unknown keys or an empty body → 400 `validation_error`. Saving
  stores all four (so the server, not the agent config, decides from then on). Audited
  `print.copies.update` `{ before, after, changed }` on the shop, actor = the superadmin.
- Shop staff read it on `GET /print-jobs/settings/` → `print_copies` (same shape); the shop's
  `PATCH /print-jobs/settings/` cannot change it. Admin → Printer → What prints shows
  "Copies (set by MeelMate support): Bill 2 · KOT 1 · …" once `custom`.
- **Enqueue** (`with_copies`): when the kind's key is stored, the payload gets `copies: n`.
  `kot_move` follows `kot`; drawer kicks never; a payload with `is_duplicate: true` (bill /
  credit-note reprint) never — reprints print once. Demoting an unprinted original to DUPLICATE
  (receipt original claim, retry of a claimed original) also drops `copies`.
- Never set (`{}`) → no `copies` in any payload: KOT copies stay with the agent's `kot_layout`.
- **`pre_bill`** (2026-11-15, asked for Mazak: "Print bill" before payment should give 2 slips,
  exactly the same): "Print bill · pay later" queues that many **separate identical PRE-BILL jobs**
  (`pre_bill_copies`), never a `copies` field — so no ORIGINAL / DUPLICATE lines and every print
  app version prints them. The first job is the one callers return / report. Paid bills keep
  `bill` copies. Superadmin › Printers › Copies shows it as "Print bill (pay later)"; no print-app
  version warning for it.
- Agent ≥ 0.7.0 prints them (print-agent.md § Copies: bill copies labelled ORIGINAL FOR
  RECIPIENT / DUPLICATE FOR SUPPLIER / EXTRA COPY). Older agents ignore `copies`; superadmin's
  Printers tab and Admin → Printer warn and name the running agents below 0.7.0
  (`copiesAgentWarning`) when any kind is above 1.

## Ops (superadmin) printer view (2026-10-18)

`IsPlatformSuperuser` only; platform tenant → 400 like the other ops shop endpoints.

- `GET /api/v1/ops/tenants/` — every shop row carries
  `print_agents_summary: { total, online, printer_issues, last_seen }`. `online` = agents with
  `is_online`; `printer_issues` = online agents whose `printer_status` ≠ `online`
  (offline or not checked); `last_seen` = newest `last_seen`/`last_poll_at` (ISO) or null.
- `GET /api/v1/ops/tenants/<id>/print-agents/` — that shop's agents, same `PrintAgent` shape as
  `GET /print-jobs/agents/`, newest first. Routing and removal: § Printer map.

UI: Superadmin → Printer cards show one line (`opsPrinterLine`: "2 running · 1 offline",
"1 running · 1 can’t reach the printer", "2 print apps, none running", "No print app connected
yet"; "· Printers module off" when the shop has agents but no `hardware.print`) and link to
**Superadmin → shop → Printers** (`?tab=printers`), which holds the **printer map** (below)
and offers **Turn on Printers** when the module is off but agents exist (saved modules +
`hardware.print` via `PATCH /ops/tenants/<id>/features/`).

## Printer map (superadmin) (2026-10-18)

Printer setup moves to **superadmin only**. Superadmin ticks what each printer (print app)
prints; stations become internal plumbing the UI never names. Shop Admin → Printer is
read-only (printer list + live dot + what each prints) plus failed-slip retry.

### Actions a printer can tick

| Tick | Internal station | Jobs |
|---|---|---|
| **Bills** | branch receipt station (`is_receipt`) | bill, credit note, Z report |
| **Cash drawer** (only with Bills) | same receipt station | drawer kick (`BranchPrintSettings.cash_drawer_enabled` + `drawer_pin`) |
| **KOT** | branch default kitchen (`is_default_kitchen`) | KOT / KOT_MOVE lines not in a KOT section |
| **KOT: <section>** | a station that is neither receipt, default kitchen nor supplier | KOT / KOT_MOVE lines of its categories |
| **Supplier** (2026-11-02) | its own supplier station (`is_supplier`) | a copy of every KOT / KOT_MOVE of the branch, all items on one slip (§ Supplier printer) |

Each tick goes to **one printer per branch** (Bills, KOT and each section are exclusive; the UI
moves a tick when it is set on another printer). **Supplier** is the exception: any number of
printers of a branch may have it. Nothing ticked = the printer prints nothing.

### Supplier printer (2026-11-02)

Many restaurants have a supplier (pass) counter that sets each tray from every counter's items.
Its printer gets a copy of **every** KOT of its branch, on top of the kitchen / section slips.

```
PrintStation.is_supplier: bool = false   # one station per supplier printer; several per branch
# slice 2 (2026-11-02): which orders a supplier printer takes
PrintStation.supplier_all_tables: bool = true   # false = only supplier_tables (+ takeaway)
PrintStation.supplier_tables: M2M tables.Table  # picked tables of its branch
PrintStation.supplier_takeaway: bool = true     # orders with no table: takeaway, token, Counter
```

- **Tick:** `supplier` on the printer card (GET row `supplier: bool`; PUT row `supplier?: bool`,
  missing = false). Not exclusive. Saving gives each supplier printer its own station in its
  branch (`Supplier`, `Supplier 2` … per branch; codes `supplier`, `supplier-2` … free in every
  branch) and keeps it while the printer keeps the tick in that branch. Unticking it, moving the
  printer to another branch or leaving it off the PUT deletes that station and **cancels its
  pending slips**. A supplier station is never a KOT section (`kot-sections` 404, never in
  `sections`), never a target of menu `print_station` codes (categories / items with its code
  are cleared on save, like Bills / Kitchen codes) and never part of a catch-all printer's map.
- **What prints** (same enqueue call, after the station slips):
  - KOT new / add-on / cancel → one `kot` job per supplier station of the order's branch that
    has a printer (`station_has_printer`) and **takes this order** (Tables below), with **all**
    lines of the send in send order, also lines whose own station prints nothing (a kitchen on
    the KDS still shows on the tray slip).
  - KOT_MOVE → one `kot_move` job per such supplier station with every moved line still to
    deliver; a station that takes the **old** side of the move (the source order's tables, or
    Takeaway when it had none) gets it too, so both trays hear about it.
- **Tables** (slice 2): a supplier station takes an order when `supplier_all_tables`, or one of
  the order's tables (`Order.table` + tables joined by a merge) is in `supplier_tables`, or the
  order has no table and `supplier_takeaway`. A table with no branch counts as the default
  branch's.
  - GET top level `tables: [{ id, branch_id, name }]` (active tables, `sort_order`, code; `name`
    = name or code). GET row `supplier_tables: UUID[] | null` (null = all tables; [] with
    `supplier_takeaway` = takeaway only), `supplier_takeaway: bool` (true when not a supplier).
  - PUT row `supplier_tables?: UUID[] | null`, `supplier_takeaway?: bool`, read only with
    `supplier: true`; missing = unchanged (a new supplier printer: all tables + takeaway).
    400 (`printers[<i>].supplier_tables` / `.supplier_takeaway`): not a list / not a boolean;
    a table that is not in the printer's branch ("Not a table of Main."); picked list empty
    and takeaway off ("Pick at least one table or Takeaway & counter.").
  - Audit tick `supplier` (all tables) or `supplier:<T1,T2,takeaway>` (codes in table order).
- **Payload** = the KOT / KOT_MOVE payload + `supplier: true`; `station_code` = the supplier
  station's code; `station_name` (every agent prints it big at the top):
  - `"Supplier"`: the order's first slip (`new`), cancel slips (`*** CANCEL KOT ***` banner) and
    move slips;
  - `"Supplier - new items"`: add-on (`kot_type: "addon"`, `** ADD-ON **` banner), only the items
    of this send.
- `kot_seq` counts per (order, supplier station). `kot_type` auto: `addon` when the order has
  other fired lines or this supplier station already got a non-cancel KOT for it, else `new`.
- Plain KOT layout (no group headings), so **no print app update**. Copies follow
  `print_copies.kot`.
- POS KOT strip and Admin slips name it by its station: `KOT 1 · Supplier`, `ADD-ON KOT 2 ·
  Supplier 2`. Agent "prints" labels (heartbeat, Admin → Printer): `Supplier`.
- `print_kot_on_send` = any printer has KOT, a section **or Supplier**. Audit tick `"supplier"`.
- UI (slice 2): a ticked Supplier chip shows "Tables: All tables | Pick tables"; Pick shows a chip
  per table of the printer's branch + **Takeaway & counter**. Under the cards, per branch with
  supplier printers: "No supplier slip for T21, T22, Takeaway & counter" while something is
  left out.
- **Shop choices** (slice 3, one per shop, kept on every branch's `BranchPrintSettings`):
  ```
  BranchPrintSettings.supplier_addon: "new_items" | "full_order" = "new_items"
  BranchPrintSettings.supplier_cancel: "small" | "full_order" | "none" = "small"
  ```
  - Map GET top level `supplier_addon`, `supplier_cancel` (the default branch's row; defaults
    without one). PUT top level, optional (missing = unchanged); another value → 400 (`details`
    key = the field); saved on every branch; audit payload `supplier_addon` /
    `supplier_cancel` + `…_before` when changed. Not part of a settings-only PUT.
  - `full_order` add-on: the slip lists every line of the order still fired (`preparing` /
    `ready` / `served`) in send order, then this send's lines with ` (NEW)` after the name;
    `kot_type: "new"` (no ADD-ON banner), `station_name: "Supplier - full order"`,
    `full_order: true`.
  - `full_order` cancel: every line still fired (a part removal shows its new qty) plus this
    cancel's lines crossed (row `cancelled: true`: `X Lime soda  -1` + `** CANCELLED **`, every
    agent ≥ 0.3.0), in send order; `kot_type: "new"`, same header, `reason` kept. Nothing left
    (whole order cancelled) → the small cancel slip.
  - `none` cancel (2027-01-01): cancels print in the kitchens only. Dishes no kitchen
    printer printed still go on a small supplier slip, so a cancel always reaches someone.
  - Print app (next build after 1.2.5): Total Qty leaves crossed rows out; older apps count them.
  - Web: Superadmin → Printers, under the cards while any printer has Supplier: **Supplier slips**
    "When items are added: New items only | Full order again (new items marked NEW)" and "When an
    item is cancelled: Small cancel slip | Full order, cancelled item crossed"; saved with the map.
- Single items in KOT sections: § KOT sections (slice 4, 2026-11-02).

### Model additions

```
PrintAgent.prints_nothing: bool = false          # superadmin set "nothing ticked"
BranchPrintSettings.routing_managed: bool = false # this branch's routing comes from the map
```

`routing_managed` is set on every branch of the shop by the first map save and never cleared by
the UI. While it is on for a job's branch (**managed routing**):

- **Enqueue:** a job whose station is null, or a station with **no assigned printer**
  (`station.agents` empty, not counting `prints_nothing` agents), is **not created** (bill, credit
  note, Z report, drawer kick, each KOT / KOT_MOVE station group; the `enqueue_*` helpers return
  `None` / `[]`). So "KOT unticked everywhere + a bar section ticked" prints only the bar slips, and
  nothing piles up as failed. A manual `POST /print-jobs/drawer/open/` whose Bills printer was
  removed gets 409 `cash_drawer_disabled` ("No printer is set up for the cash drawer in this
  branch."; the manager approval is not used up).
- **Poll:** unchanged, except `prints_nothing` agents claim nothing. There are no catch-all
  agents left after a save (every printer is either ticked or `prints_nothing`), so a slip whose
  printer is offline waits, times out and shows in Failed slips (retry when it is back). No more
  bills falling to the kitchen printer.
- **New print app:** a new `agent_id` (first heartbeat or poll) in a shop with any
  `routing_managed` branch is created `prints_nothing = true` until superadmin ticks something.

Unmanaged branches (map never saved) keep the old behaviour exactly: single-printer shops need no
setup; agents without stations are catch-all.

`effective_stations(agent)` → `[]` when `prints_nothing`. `PrintAgent.routing` gains `"none"`
(`prints_nothing`). `PrintAgent.stations[]` items gain `is_receipt`, `is_default_kitchen`, and the
agent row gains `prints_nothing`. `GET /print-jobs/settings/` → `branches[]` gain `routing_managed`.

### Paper width (2026-10-24)

Asked 2026-10-24: the printer's paper (58 / 80 mm) is chosen by superadmin, not the shop.

- `PrintAgent.paper_mm: 58 | 80 | null` (null = the print app's own `paper:` config, as before).
  Settable on **any** app version: an app older than 0.8.0 keeps its own config until it is
  updated, but bills printed from the browser use it at once (receipt chain below).
- `Tenant.receipt_paper_mm: 58 | 80` (default 80, `db_default` 80): the shop's paper for bills
  printed from the browser when no print app's paper is known for Bills — e.g. a shop with no print
  app at all (browser printing only). Set by superadmin in the printer map.
- `PrinterMapRow` adds `paper_mm: 58 | 80 | null`, `reported_paper_mm: 58 | 80 | null` (what the
  app last said it uses, heartbeat `meta.paper_mm`) and `supports_paper: bool` (agent_version ≥
  0.8.0: the app itself prints on the setting). `PrinterMap` adds top-level `receipt_paper_mm`.
- `PUT …/printer-map/` row accepts `paper_mm?: 58 | 80 | null` (any app version); missing =
  unchanged. Anything else → 400 `validation_error` `printers[<i>].paper_mm` ("Paper must be 58 or
  80 mm"). Top-level `receipt_paper_mm?: 58 | 80`; missing = unchanged; anything else (null too) →
  400 `receipt_paper_mm` (same message). Audited in `print.map.update`: per printer `paper:<mm>` in
  the before / after lists when set; `receipt_paper_mm` (the value after) and
  `receipt_paper_mm_before` when it changed.
- **Settings-only PUT:** a body **without** `printers` but with `receipt_paper_mm` and / or
  `print_job_timeout_seconds` saves only those shop settings. Routing, printers, `routing_managed`
  and the `print_bill_on_close` / `print_kot_on_send` switches are untouched, so a shop with no
  print app can set its browser paper without switching to managed routing (a later print app still
  prints everything until the map is saved). Audit payload `{ settings_only: true,
  receipt_paper_mm?, receipt_paper_mm_before?, print_job_timeout_seconds? }`. A body with neither
  `printers` nor a setting → 400 `printers` as before.
- Heartbeat response (`POST /print-jobs/agent/heartbeat/`) adds `paper_mm: 58 | 80 | null`.
- Receipt payload (receipt.md) adds `paper_mm: 58 | 80` for browser printing: the branch's Bills
  printer (the agent holding the branch's receipt station) → its `paper_mm`, else its
  `reported_paper_mm`, else the shop's `receipt_paper_mm` (default 80). `prints_nothing` agents
  never count; when (unmanaged) several agents hold it, the newest `last_seen` wins. One query
  (`printjobs.services.bill_paper_mm`; the shop value is on the tenant already).
- `PrintAgent.paper_mm` has a DB check (`null` or 58 / 80). PUT writes it only for listed rows that
  send the key; an unlisted printer keeps its paper. `reported_paper_mm` counts only an integer 58
  / 80 in `meta.paper_mm` (`"58"`, 72, `true` → null). The Superadmin UI sends `paper_mm` for every
  row and `receipt_paper_mm` on every map save (settings-only body when the shop has no printer).
- UI: Superadmin → shop → Printers, each printer card: **Paper** — "From the print app (58 mm)"
  (shows `reported_paper_mm` when known) · 58 mm · 80 mm, always enabled. An app older than 0.8.0
  says "This print app (0.7.0) keeps its own paper setting until it's updated to 0.8.0." plus
  "Bills printed from the browser use this now." when it holds Bills and a paper is set. By the
  slip timeout (shown even with no printer): **Paper for bills printed from the browser** — 58 mm ·
  80 mm (`receipt_paper_mm`).

### `GET /api/v1/ops/tenants/<id>/printer-map/`

`IsPlatformSuperuser`; platform tenant → 400 like the other ops shop endpoints.

```
PrinterMap {
  managed: bool                         # any branch routing_managed (map saved at least once)
  print_job_timeout_seconds: int
  receipt_paper_mm: 58 | 80             # § Paper width: shop's browser-bill paper (default 80)
  branches: [{ id, name, is_default }]
  categories: [{ id, name, print_station }]       # active categories; print_station = section code or ""
  sections: [{ id, branch_id, code, name, category_ids: UUID[], item_ids: UUID[] }]   # sort_order, name
  items: [{ id, name, category_id, print_station }]   # active menu items; print_station = section code or "" (slice 4)
  tables: [{ id, branch_id, name }]    # § Supplier printer → Tables: active tables to pick from
  supplier_addon: "new_items" | "full_order", supplier_cancel: "small" | "full_order" | "none"  # § Supplier printer → Shop choices
  printers: [PrinterMapRow]             # online first, then newest last_seen
}
PrinterMapRow {
  id, agent_id, device_label, transport, os_name, agent_version,
  is_online, printer_status, printer_online, printer_error, last_seen, last_poll_at, meta
  branch_id: UUID          # branch of its effective stations (first in branch order when they span
                           # several), else branch_code match, else default branch
  mode: "set" | "default" | "nothing"   # set = has stations; default = catch-all (never set up); nothing = prints_nothing
  bills: bool, kot: bool, cash_drawer: bool, drawer_pin: 0 | 1, section_ids: UUID[]
  supplier: bool           # § Supplier printer (2026-11-02): has its own supplier station
  supplier_tables: UUID[] | null, supplier_takeaway: bool   # § Supplier printer → Tables
  supports_routing: bool   # agent_version ≥ 0.4.0 (or it polled with its agent_id); older apps
                           # print everything regardless of ticks
  paper_mm: 58 | 80 | null          # § Paper width (2026-10-24): superadmin's; null = app config
  reported_paper_mm: 58 | 80 | null # heartbeat meta.paper_mm (agent ≥ 0.8.0)
  supports_paper: bool              # agent_version ≥ 0.8.0 (version only; a poll does not prove it).
                                    # paper_mm can be set either way (browser bills use it)
}
```

`branches` lists active branches (`-is_default`, `code`); PUT accepts any branch of the shop.

- `mode: "set"` → ticks from its effective stations: receipt → `bills`; default kitchen → `kot`
  (a station with both flags → both); others → `section_ids`. `cash_drawer` = `bills` and the
  branch drawer is on.
- `mode: "default"` → what it prints in practice: the roles in its branch no other printer holds
  (Bills, KOT and every section of the branch; `set` printers' roles are taken first). When two
  printers would claim the same role, the **first in list order** keeps it (same for colliding
  `set` printers). **GET always returns a map PUT accepts unchanged**, so Save with no edits makes
  today's routing explicit.

### `PUT /api/v1/ops/tenants/<id>/printer-map/`

```
{
  printers: [{ id, branch_id?, bills, kot, cash_drawer, drawer_pin?, section_ids?, supplier?,
              supplier_tables?: UUID[] | null, supplier_takeaway?: bool,
              paper_mm?: 58 | 80 | null }],   # § Paper width: missing = unchanged
  print_job_timeout_seconds?: int        # clamped 5–600
  receipt_paper_mm?: 58 | 80             # § Paper width: missing = unchanged
  supplier_addon?: "new_items" | "full_order"   # § Supplier printer → Shop choices
  supplier_cancel?: "small" | "full_order" | "none"
}
# or settings only (no `printers`): { receipt_paper_mm?, print_job_timeout_seconds? } — § Paper width
```

PUT is the **whole map**: printers not listed get `prints_nothing = true` and no stations.

400 `validation_error` (`details` names the field) when: `printers` is not a list; an unknown or
duplicate printer id; `branch_id` not a branch of the shop; `bills` / `kot` / a section ticked on
two printers of one branch ("Bills can print on only one printer in Main. Untick it on one of:
counter-pc, kitchen-pc."); `cash_drawer` without `bills`; a section id that is not a section of
that printer's branch; `drawer_pin` not 0/1; a non-boolean tick; `paper_mm` not 58 / 80 / null
("Paper must be 58 or 80 mm"); `print_job_timeout_seconds` not a whole number. `details` keys:
`printers`, `print_job_timeout_seconds`, or `printers[<i>].<field>` (`i` = index in the request;
for a tick on two printers, the second one). A missing tick = `false`; missing `branch_id` = the
printer's branch in GET. Nothing is written when any check fails.

Applied in one transaction, per branch of the shop:

1. **Split** a station that is both receipt and default kitchen: it keeps `is_receipt`; a new
   `Kitchen` station (code `kitchen`, else `kitchen-2`, …) takes `is_default_kitchen` and its agent
   links. Categories / menu items whose `print_station` is the old code are cleared to `""`
   (they were reaching it as the kitchen).
2. **Create on demand:** Bills ticked and no receipt station → `Bills` (`bills`, `is_receipt`);
   KOT ticked and no default kitchen → `Kitchen` (`is_default_kitchen`). Unticked role stations stay
   (with no printer, managed routing skips their jobs). Codes of split / created stations are free
   in **every** branch of the shop (`kitchen-2` if another branch has a `kitchen` section).
   After 1–2, any category / menu item whose `print_station` is the code of a receipt or default
   kitchen station (and of no section in any branch) is cleared to `""` too: the map shows such a
   category as plain KOT, so that is where it prints after the save (e.g. a category pointed at a
   receipt-only `counter` station). Audit payload `cleared_codes`.
3. **Assign:** each listed printer's stations = its ticks; `prints_nothing = not ticks`. A
   Supplier tick keeps (or creates) the printer's own supplier station in its branch; supplier
   stations no printer keeps are deleted and their pending slips cancelled (§ Supplier printer).
4. **Branch settings** (row created if missing): `routing_managed = true`;
   `cash_drawer_enabled` = the branch's Bills printer has `cash_drawer`; `drawer_pin` from that
   printer when sent.
5. **Shop switches:** `print_bill_on_close` = any printer has Bills; `print_kot_on_send` = any
   printer has KOT, a section or Supplier (keeps the POS print pill / KOT strip right).
6. Audited `print.map.update` `{ before, after }` (per printer `agent_id → ["bills", "kot",
   "cash_drawer", "section:<code>", "supplier", "paper:<mm>"]`; paper only when set) on the shop, actor =
   the superadmin; also
   `print_bill_on_close`, `print_kot_on_send`, `print_job_timeout_seconds` and, when they happened,
   `split` / `created` (station codes) and `cleared_codes`.

Response: the new `PrinterMap`.

### KOT sections — `/api/v1/ops/tenants/<id>/kot-sections/`

- `POST` `{ name (1–64), branch_id? (default branch), category_ids?: UUID[], item_ids?: UUID[] }`
  → 201 section `{ id, branch_id, code, name, category_ids, item_ids }`. Code = slug of the name (`section` when the name
  has no latin letters), unique in the branch (`-2`, `-3` …) and never the code of a Bills /
  Kitchen station in any branch. A second section with the same name (any case) in the branch →
  400. `category_ids` omitted = categories already pointing at the code stay; sent = replace (below).
- `PATCH <section_id>/` `{ name?, category_ids?, item_ids? }` — code immutable (`code` /
  `branch_id` in the body → 400; none of the three keys → 400). `category_ids` replaces the set: listed categories get
  `print_station = code` (a category is in at most one section, so this moves it); **active**
  categories with this code that are not listed go back to `""` (an inactive one keeps its section
  for when it comes back).
- **Single items** (2026-11-02 slice 4): `item_ids` replaces the section's items the same way on
  `MenuItem.print_station` (listed items get the code, so an item is in at most one section and
  ticking moves it; active items with the code not listed go back to `""`). An item's own
  section wins over its category's (§ Routing: item → category → default kitchen), e.g.
  Beverages → Juice counter but Tea → Tea counter. Unknown item id → 400 `item_ids`.
- `DELETE <section_id>/` → `{ id, deleted: true }` — station deleted (queued jobs unrouted, links
  dropped). A printer left with no station in a managed branch becomes `prints_nothing`. Categories
  and menu items with its code → `""` unless another branch still has a section with that code.
- Only stations that are neither receipt nor default kitchen are sections (others → 404). Unknown
  category id → 400. Audited `print.section.create|update|delete` (`object_type: "PrintStation"`,
  payloads carry `item_ids` too).
- An item cannot be sent back to the plain KOT printer while its category is in a section (pick
  the other items of that category one by one instead).

### `DELETE /api/v1/ops/tenants/<id>/print-agents/<agent_pk>/`

Superadmin twin of the shop delete: same rules (409 `agent_online` while running), audited
`print.agent.delete`, actor = the superadmin.

### Shop lockdown

Shop staff (every role) get **403 `managed_by_support`** ("Printer setup is managed by MeelMate
support.") on `PATCH|DELETE /print-jobs/agents/<id>/`, `POST /print-jobs/stations/`,
`PATCH|DELETE /print-jobs/stations/<id>/` and `PATCH /print-jobs/settings/` — before any lookup,
so any id (another shop's too) gets the same 403. Token A + slug B is still 403 `tenant_mismatch`.
Reads, retry and `POST /print-jobs/drawer/open/` are unchanged. `Category.print_station` /
`MenuItem.print_station` are **read-only** on the shop catalog API (input ignored; a PATCH with
nothing else → 400 "No fields to update").

### UI

- **Superadmin → shop → Printers** (cards like the print app, 2026-10-25): printers **grouped by
  computer** (heartbeat `meta.computer`, print app ≥ 1.0.0: "Dev-Mac · Mac · MeelMate Print 1.0.0 ·
  3 printers"; apps without it last under "Older print apps"; no group titles when no printer
  says its computer). A card per printer: dot (green live, amber live but printer not ready, grey
  offline), the **name the shop gave it in the app** (`device_label`; old generic labels such as
  `foodchow-auto` / `usb-printer` / `host:port` fall back to the agent_id) + agent_id in small
  text, connection ("LAN · 127.0.0.1:9101", "Mac printer", "Bluetooth"), printer status, last seen,
  OS (Mac / Windows), version. **Prints** ticks are chips (still checkboxes for keyboards and
  screen readers; the hint is the chip's description and tooltip): Bills (also credit notes and
  Z report) · Cash drawer (needs Bills; kick pin under the chips) · KOT · one chip per KOT section
  of its branch · Supplier (every KOT, 2026-11-02; never moves off another printer). "Moved from Counter printer" (the other printer's name) under the chips when a
  tick moves. Branch picker only when the shop has more than one branch. `mode: "default"` cards
  say "Not set up yet: …". Apps below 0.4.0: ticks disabled + update warning. Delete on offline
  cards. One **Save** for the whole map. Below: KOT sections, slip timeout, Copies per print, **Bill
  printing** (2026-10-29, superadmin only: what prints when a bill is paid; quick-bill.md §
  Printing when a bill is paid; it was on Admin → Printer 2026-10-25 → 10-29).
- **Admin → Printer:** printers by name (agent_id small) with ● Live / ○ Offline, printer problem,
  "Prints: Bills, Cash drawer, KOT, KOT: Bar" / "Nothing" / "Everything (not set up yet)", copies
  line, "Printer setup is managed by MeelMate support.", then Failed / Completed
  slips with Retry. No printer edit controls.
- **Admin → Menu → Categories:** the KOT station picker is removed.

## API

**Agent** (`Authorization: PrintAgent <token>`; only these three)

- `GET /api/v1/print-jobs/?status=pending[&agent_id=&stations=kitchen,bar&branch=main&kinds=bill,kot,…,drawer_kick&limit=]`
  — expires stale jobs, then **claims** and returns fresh pending jobs routed to this agent.
  No `agent_id` = legacy catch-all; no `kinds` = every kind except `drawer_kick`.
  `agent_id` also records `last_poll_at` and the declared stations/branch (creates the agent
  row if the heartbeat has not yet).
  An idle shop answers a known `agent_id` from the cache for up to 15 s (§ Poll shortcut).
- `POST /api/v1/print-jobs/<id>/ack/` — `failed` clears `claimed_at`
- `POST /api/v1/print-jobs/agent/heartbeat/` — also expires stale jobs; optional
  `stations: string[]`, `branch: string`, `printer_status` (see "Printer status").
  Response: the `PrintAgent` plus `shop: { name, slug }` (0.6.0 — the Mac app shows
  "Connected to <shop>" after setup). `shop.name` = `Tenant.name` (trade name), not `legal_name`.
  Plus `paper_mm: 58 | 80 | null` (2026-10-24, § Paper width; agent ≥ 0.8.0 prints on it and
  reports what it uses in `meta.paper_mm`).
  Plus `prints: string[]` (2026-10-25, agent ≥ 0.10.0 shows it read-only): what this printer
  prints in Superadmin's words — `["Bills", "Cash drawer", "KOT", "KOT: Bar"]`, `[]` = nothing
  (`prints_nothing`), `["Everything (not set up yet)"]` = catch-all (`agent_prints_labels`, same
  rules as web `agentPrintsLabels`; Cash drawer = Bills station in a branch with the drawer on).
  The 0.10.0 app also sends `meta.printer_id` + `meta.computer` (print-agent.md § Several printers).
  A new `agent_id` (first heartbeat or first poll) switches the shop's Printers module on
  (plan-modules.md § Auto-on).

**Shop staff**

- `GET /api/v1/print-jobs/?status=failed|printed|…&kind=&order=<uuid>` (floor roles).
  `order` (2026-10-17) returns that order's jobs, newest first; another shop's order → `[]`.
  The POS ticket polls `?order=<id>&kind=kot&limit=20` (see "POS print status").
  `order` must be a UUID, else 400 `validation_error` (`details.order`); blank = no filter.
  Staff-only: the agent poll (status missing or `pending`) ignores it, and an agent token with
  any other status plus `order` gets 403 `staff_required`.
- `POST /api/v1/print-jobs/<id>/retry/`
- `POST /api/v1/print-jobs/retry/` — `{ ids?: UUID[] }` (omit = all failed, capped)
- `GET|PATCH /api/v1/print-jobs/settings/` — GET any member; PATCH **403 `managed_by_support`** since
  2026-10-18 (§ Printer map).
  `{ print_job_timeout_seconds, print_bill_on_close, print_kot_on_send, print_copies (read-only, § Copies), branches: BranchPrintSettings[] }`
  (`branches[]` carry `routing_managed`). The superadmin map sets all of these now: timeout (clamped
  5–600), the two switches (derived from the ticks) and each branch's drawer (audited
  `print.map.update`). The old shop PATCH body (`print_job_timeout_seconds`, `print_bill_on_close`,
  `print_kot_on_send`, `{ branch_id?, cash_drawer_enabled?, drawer_pin? }`, audited
  `print.settings.update`) is gone.
- `GET /api/v1/print-jobs/agents/` (floor roles)
- `PATCH /api/v1/print-jobs/agents/<id>/` — **403 `managed_by_support`** (2026-10-18; was `{ station_ids }`;
  superadmin assigns with `PUT /ops/tenants/<id>/printer-map/`). Any id, another shop's too → the same 403.
- `DELETE /api/v1/print-jobs/agents/<id>/` — **403 `managed_by_support`**; superadmin uses
  `DELETE /ops/tenants/<id>/print-agents/<agent_pk>/` with these rules — forget an old print app.
  409 `agent_online` while `is_online` (a running app re-registers on its next heartbeat — quit it
  first). Its jobs keep `claimed_by`; station links go with the row. Audited `print.agent.delete`
  `{ agent_id, device_label, agent_version, last_seen }`. Response `{ id, deleted: true }`.
  Another shop's agent (under this shop's ops URL) → 404. Superadmin → shop → Printers offers Delete on
  offline cards only.
- `GET /api/v1/print-jobs/stations/` (floor roles) · `POST` **403 `managed_by_support`** (was owner/manager)
  `{ name, code?, branch_id?, is_default_kitchen?, is_receipt?, sort_order? }` — code defaults to a
  slug of the name; duplicate code in the branch → 400.
- `PATCH|DELETE /api/v1/print-jobs/stations/<id>/` **403 `managed_by_support`** (was owner/manager). `code` and `branch_id` are
  immutable. Delete leaves queued jobs unrouted (they fall to catch-all agents).
- `POST /api/v1/print-jobs/drawer/open/` — `{ reason (≥ 3 chars), branch_id? }` (billing roles).
  Needs `Approval.OPEN_DRAWER` (`open_drawer`, unbound) for non-managers → 403
  `manager_approval_required`. 409 `cash_drawer_disabled` when the branch has the drawer off (or,
  managed routing, no printer holds its Bills).
  Enqueues a `drawer_kick` (`reason: "no_sale"`) and writes AuditLog `cash_drawer.open`
  `{ reason, branch_id, print_job_id, approved_by }`. Branch = body, else `X-Branch-Id`, else default.

## POS print status (2026-10-17)

Both need the shop's Printers module. The **printer pill** shows when anything prints by
itself (`print_bill_on_close` or `print_kot_on_send`, 2026-10-18: a bills-only counter keeps
its pill); the **KOT strip** only when `print_kot_on_send` is true (`usePosPrintGate("printer" | "kot")`).

- **Printer pill** (POS floor + ticket header): `GET /print-jobs/agents/` every 15 s, every
  3 s while the pill is amber (2026-10-30, `printerPillPollMs`; with print app 1.2.2 a printer
  switched back on turns it green in ~6 s), paused while the tab is hidden. Only agents with
  `is_online` count; retired agents whose app is off are ignored while any agent runs.

  | State | Pill |
  |---|---|
  | every running agent has `printer_online` | green `Printer online` |
  | a running agent's printer is `offline` | amber `Printer offline` (names the agent when several; tap = `printer_error`) |
  | a running agent's printer is `unknown` | amber `Printer not checked` (hint: choose the printer in the print app) |
  | agents exist, none `is_online` | red `Print app offline` |
  | no agents at all / loading / device offline | hidden (Admin topbar: `Set up printer`) |

  Each state has a text label and its own dot shape, never colour alone. Admin topbar badge
  uses the same rules (`printerPillState` in `web/src/lib/printing.ts`).
- **KOT status strip** (ticket page): after `send-kitchen` (and on ticket load), poll
  `GET /print-jobs/?order=<id>&kind=kot&limit=20` every 1.5 s while any job is `pending` or
  `printing`, stop after 60 s or when all are final. Show the latest send (jobs **created**
  within 5 s of the newest — `created_at`, because a manual retry resets `queued_at`), one
  chip per station:

  | Job status | Chip |
  |---|---|
  | `pending` | `KOT 3 · Kitchen — Sent` |
  | `printing` | `… — Printing` (agent took it) |
  | `printed` | `… — Printed ✓` |
  | `failed` | `… — Not printed` + `error_message` + **Retry** (`POST /print-jobs/<id>/retry/`) |
  | `cancelled` | hidden (a send whose jobs are all cancelled shows nothing) |

  `KOT <kot_seq>` from the payload (`ADD-ON` / `CANCEL` prefix from `kot_type`); station name
  from `station_name` (omitted when ""). Offline-queued sends show nothing until synced.
- **Bill slip** (ticket bill panel, 2026-10-29, `lib/pos/preBillSlip.ts`): after **Print bill** /
  **Reprint** queued a pre-bill (`POST /billing/invoices/<id>/print/` → `print_job_id`), and once
  when an open bill loads, `GET /print-jobs/?order=<id>&kind=bill&limit=10`; the newest job whose
  payload has `is_provisional: true` and this bill's `invoice_id`. Polled every 1.5 s while it is
  `pending` / `printing` (the list call times stale jobs out, so it always ends).

  | Slip | Stamp on the bill | Bill bar · tile |
  |---|---|---|
  | `pending` / `printing` | grey **PRINTING…** (Please wait) | `Bill open · printing…` · tile **Printing…** (disabled); leaving keeps the bill |
  | `printed` | red **PRINTED** (Not paid) | `printed` · **Reprint** (marker re-read) |
  | `failed` | amber **NOT PRINTED** (reason, quick-bill.md § Pre-bill slip) | amber outline `not printed — tap Print bill` (or `— tap Reprint` when an earlier slip printed) · **Print bill** / **Reprint** |

  2026-10-30: the stamp and words are Counter's (`preBillStamp()`); the ticket's "Sending the bill
  to the printer…" / "Bill printed — …" notes and the red "Bill not printed — …" pop-up are gone
  (Mazak: two screens, two ways of saying the same thing).

  **Counter** (2026-10-30) follows the same slip on its printed-bill panel: the job id comes from
  quick-sale `bill` / quick-edit `meta.pre_bill_job_id` and from Reprint's `print_job_id`
  (quick-bill.md § Pre-bill slip).

## Triggers

**Printers switch off** (`hardware.print`, plan-modules.md, 2026-10-29): none of the triggers below
queues a job (KOT, KOT move, bill, pre-bill, credit note, Z report, drawer kick);
`POST /billing/invoices/<id>/print/` → 409 `no_bill_printer`; the agent poll answers `[]` (an app
already registered is not told anything else; a **new** app still turns Printers on, § Auto-on).
Browser print (receipt page, original / DUPLICATE claim, reprint) works as before. Printer
management endpoints answer 403 `feature_disabled`; `GET /print-jobs/settings/` stays open.

- Invoice close / reprint → BILL if `print_bill_on_close` (close skips it per the shop's `paid_bill_print` — quick-bill.md § Printing when a bill is paid); `POST /billing/invoices/<id>/print/` → BILL (original or pre-bill) on request
- Quick bill "Print bill" (open bill) → BILL pre-bill if `print_bill_on_close` (order-linked, never the original)
- Credit note issue / reprint → CREDIT_NOTE if `print_bill_on_close`
- Day close (Z) → Z_REPORT if `print_bill_on_close`
- Send kitchen → KOT (`new`/`addon`) per station if `print_kot_on_send`
- Void fired line / cancel order → KOT `cancel` per station if `print_kot_on_send`
- Live cash payment → DRAWER_KICK if the branch has `cash_drawer_enabled`
- Open drawer (no sale) → DRAWER_KICK

Agents older than 0.3.0 print "Unknown job kind" for `credit_note` / `z_report`; update the
cafe agent before relying on them. Station routing needs agent 0.4.0 on station printers
(older agents are catch-all); drawer kicks need 0.4.0 on the receipt printer.

## Agent

See `docs/v2/types/print-agent.md` + `print-agent/core/` (shared agent) and `print-agent/macos/` (Mac app).


## Kitchen never misses a dish (2027-01-01)

### Quantity change

`POST /orders/lines/<id>/quantity/` on a line already sent prints a slip with only the difference:
`+` → **ADD-ON** (extra plates), `−` → **CANCEL** (plates taken off, with the reason). Same routing
and supplier copies as any KOT; a `full_order` supplier slip lists the plates sent before, then the
new ones as `(NEW)`. A line not sent yet prints nothing (its KOT has the full quantity). Every tap
is one slip.

### Section without a printer

Managed branches: a dish whose KOT section has no printer goes to the main kitchen's printer, on the
same slip as that kitchen's other dishes. The main kitchen without a printer stays without a slip
(that kitchen may use only the kitchen screen). `GET /print-jobs/settings/` → `kot_gaps:
[{ section, prints_on }]` (`prints_on` "" = no slip at all); Admin → Printer warns with it.

### Failed slip alert

`GET /print-jobs/agents/` (the pill's 15 s poll) also runs the timeout sweep and answers
`meta.failed_slips`: `PrintJob[]`, kinds `kot` / `kot_move`, `failed`, queued in the last hour, newest
first, ≤ 10, only the branch of the request (`X-Branch-Id`); [] when no print app that prints was
heard from in 7 days (kitchen screen only). Every POS screen shows a red band with a beep every 10 s until **Print again** (bulk
retry) or **Told the kitchen** (put away on this device until the slip fails again).

### Reprint

`POST /print-jobs/<id>/reprint/` `{ client_uuid? }` → 201 a new job, the same lines. Only a `printed`
`kot` / `kot_move`, else 400 `print_error`. Same permission as retry; audited
`print.kitchen_slip.reprint`. The copy prints once whatever the shop's KOT copies
and uses no KOT number (`reprint_of`). It has `is_reprint: true`, `station_name` "Kitchen - REPRINT" and
reason "REPRINT - do not cook twice", so print apps ≥ 0.4.0 show it with no update. A retry of a slip
an app took and never answered for is marked the same way. POS: ticket → More → **Kitchen slips**.

## Printed is final (slice 1, CAT 8, 2026-11-07)
`POST /print-jobs/<id>/ack/`: once a job is `printed`, a later `printing` / `failed` / `cancelled` ack is ignored (200, job unchanged). A repeated `printed` is fine. So a late or out-of-order ack can't turn a printed slip back to "not printed" (which led to Retry and a double KOT). Still open: only the claiming app may ack (needs a check of every client that acks first).

## Print app log + printer trouble (agent 1.2.6, 2026-11-10)

Why: Mazak (9 Nov 15:14–15:22) lost 28 bills to a frozen Windows USB print app and we only heard
from the client. The print app's log lived only on the shop PC. Now superadmin can pull it, the
app sends it by itself after a freeze, and Superadmin shows printer trouble without a phone call.

### Model

```
PrintAgent += log_requested_at: datetime | null   # superadmin asked; cleared by the next upload

PrintAgentLog (TenantAwareModel) {
  id: UUID
  agent: FK PrintAgent (CASCADE)
  reason: "requested" | "restarted_after_freeze" | "crash"
  text: string            # ≤ 262144 chars (256 KiB); server truncates from the START (keeps the end)
  agent_version: string
  computer: string        # meta.computer at upload
  created_at
}
```
Keep the newest **10** per agent and nothing older than **30 days** (pruned on every upload).
Secrets: the app strips them before upload; the server also masks `PrintAgent <token>`,
`token: …` / `"token": "…"` values and `Authorization:` headers before saving.

### Agent (`Authorization: PrintAgent <token>`)

- Heartbeat response += `send_log: bool` — true while `log_requested_at` is set.
- `POST /api/v1/print-jobs/agent/log/` — `{ agent_id, reason, text, agent_version? }`.
  `reason` not in the list → `requested`. Unknown `agent_id` → 404. Body text > 256 KiB is cut
  (keep the end). Saves a `PrintAgentLog`, clears `log_requested_at` when `reason == "requested"`,
  returns `{ id, created_at }` (201). Rate limit: 6 uploads / agent / 10 min → 429.
  Shop staff tokens → 403 (agent only, like ack).

### Superadmin (`IsPlatformSuperuser`, platform tenant → 400, another shop's agent → 404)

- `POST /api/v1/ops/tenants/<id>/print-agents/<agent_pk>/log-request/` → sets `log_requested_at=now`,
  audited `print.agent.log_request { agent_id }`, returns the agent row (`log_requested_at` set).
  Works while offline too (the app sends it when it next starts).
- `GET /api/v1/ops/tenants/<id>/print-agents/<agent_pk>/logs/` → newest first
  `[{ id, reason, created_at, agent_version, computer, size }]` (no text).
- `GET /api/v1/ops/tenants/<id>/print-agents/<agent_pk>/logs/<log_id>/` → `{ …, text }`.
  Reading is audited `print.agent.log_read { agent_id, log_id }`.
- Ops agent rows (`GET /ops/tenants/<id>/print-agents/`) += `log_requested_at`,
  `last_log: { id, reason, created_at } | null`, `failed_30m: int` (this agent's failed jobs,
  `claimed_by == agent_id`, created in the last 30 min).

### Printer trouble (Superadmin)

`print_agents_summary` (on `GET /ops/tenants/`) += 
`trouble: null | { kind, failed_30m, last_error, since }`:
- `failed_30m` = the shop's print jobs with status `failed` created in the last 30 min
  (any kind except `drawer_kick`), `last_error` = the newest one's `error_message` (≤ 200),
  `since` = the oldest of them.
- `kind`: `"app_silent"` when the newest failure says the print app was offline (error starts
  `Timed out` and `claimed_by` is empty), else `"printer_failing"`. `trouble` is set when
  `failed_30m >= 3`, or when any agent had `restarted_after_freeze`/`crash` log in the last 24 h
  (`kind: "app_restarted"`, `failed_30m` may be 0).

UI: Superadmin shop list / Printer card: red line "⚠ 28 bills not printed in 30 min · print app
not answering" (or "· printer: <last_error>", or "Print app restarted after a freeze today").
Superadmin → shop → Printers: same red banner on top; each printer card gets **Get log**
(→ log-request; button shows "Asked · waiting for the app…" while `log_requested_at` is set and
polls the agents list every 5 s for up to 2 min) and a **Logs** list (time · reason · size ·
View / Download .txt). View opens the text in a monospaced panel, end of the log first.

## Paper low + printer check (agent 1.2.6, 2026-11-10)

Why: the user wants a warning **before** the roll runs out (default 5 bills left), per printer,
with an on/off switch, and a check at connect that finds what the printer can do. Mazak's printer
is a POSiFLOW KP307 (USB + WiFi). Later (1.2.7, not here): USB→WiFi backup, live paper/cover on
POS, morning self-check, second-printer backup, paper-use report, KOT buzzer, logo, tray reprint.

### How paper left is known (two sources, whichever warns first)

1. **Sensor** — the app asks the printer `DLE EOT 4` (0x10 0x04 0x04, ESC/POS "paper roll
   sensor status") and reads one reply byte: `0x0C` bits = **near end**, `0x60` bits = **paper
   out**. Only printers that answer (bidirectional USB / LAN / BT serial) and have the sensor.
   Asked at every printer check (15 s idle) and after each job; 1 s reply limit; no answer = no sensor reading.
2. **Counter** — the app measures each printed slip (`paper_used_mm`, from the rendered lines,
   feeds and images) and sends it with the `printed` ack. The **server** adds it up since the
   last "New roll" and compares with the roll length.

### Model

```
PrintAgent +=
  paper_low_enabled: bool = true
  roll_length_m: decimal | null      # null = default by paper width: 80 mm → 50 m, 58 mm → 25 m
  paper_low_bills: int = 5           # warn when this many bills or fewer are left (1–50)
  roll_started_at: datetime | null   # last "New roll fitted" (null = since the app was added)
  roll_used_mm: int = 0              # sum of printed slips since roll_started_at
  avg_bill_mm: int | null            # rolling average of the last 20 BILL slips (null until 3)
```

### Agent

- Ack `printed` body += `paper_used_mm: int` (optional; old apps send nothing → counter not fed).
- Heartbeat body `meta` += `paper_sensor: "near_end" | "ok" | "out" | "no_answer"` and
  `capabilities` (from the printer check, below).
- Heartbeat response += `paper: PaperState | null` (null when `paper_low_enabled` is false) so the
  app can turn its tray icon amber with "Paper low · about 4 bills left".

```
PaperState {
  enabled: bool
  low: bool                       # sensor near_end/out, OR counter bills_left <= paper_low_bills
  source: "sensor" | "counter" | null   # which one said low (sensor wins)
  bills_left: int | null          # counter: (roll − used) / avg_bill_mm, floor ≥ 0; null if unknown
  used_pct: int | null            # counter: used / roll, 0–100
  roll_length_m: number           # effective (default applied)
  roll_started_at: datetime | null
  sensor: "near_end" | "ok" | "out" | "no_answer" | null
}
```

**Auto new roll:** when the sensor goes `out` → `ok`/`near_end`, the server resets the counter
(`roll_started_at = now`, `roll_used_mm = 0`), audited `print.agent.new_roll { source: "sensor" }`.

### Shop staff (floor roles)

- `GET /print-jobs/agents/` rows += `paper: PaperState | null`.
- `POST /api/v1/print-jobs/agents/<id>/new-roll/` → counter reset, audited
  `print.agent.new_roll { source: "staff" }`, returns the row. Allowed for floor roles (not
  `managed_by_support`: changing paper is daily work).

### Superadmin

- Printer map row (GET) += `paper_low_enabled, roll_length_m, paper_low_bills, paper: PaperState | null,
  capabilities: Capabilities | null`; PUT row accepts `paper_low_enabled?, roll_length_m?
  (5–300 or null), paper_low_bills? (1–50)` (missing = unchanged), audited in `print.map.update`.
- `POST /api/v1/ops/tenants/<id>/print-agents/<agent_pk>/new-roll/` — same as staff.

### Printer check (`capabilities`, run at Add printer / Connect and from "Check printer")

```
Capabilities {
  checked_at: datetime
  answers_status: bool            # replied to DLE EOT at all
  paper_sensor: "near_end" | "out_only" | "none" | "unknown"
                                  # near_end = reported a near-end bit at least once, or the
                                  # person ticked "has a paper-low sensor"; out_only = answers
                                  # but never showed near-end yet; none = no answer
  cover_sensor: bool | null       # DLE EOT 2 bit 0x04 seen working
  cutter: "yes" | "no" | "unknown"     # from the person's answer on the test slip
  drawer: "yes" | "no" | "unknown"     # optional step, skipped when the shop has no drawer
  paper_mm: 58 | 80 | null        # from the ruler slip answer
  connections: [{ transport: "usb" | "network" | "bluetooth" | "windows" | "cups", label, address }]
                                  # every way the app found this printer (backup route = 1.2.7)
}
```
Steps in the print app's Printers window ("Check printer"): 1 sensors (automatic, no paper used);
2 a short test slip with a 58/80 ruler + cut → "Did the paper cut?" (Yes / No / No cutter) and
"Which ruler fits?" (58 / 80); 3 optional "Open the cash drawer" (Yes it opened / No drawer);
4 connections found. Each answer is optional; skipped = `unknown`.

### UI

- **POS (Counter + ticket, `PrinterStatusPill`):** when a bill printer has `paper.low`: amber
  line "Paper low · about 4 bills left" (sensor: "Paper low · change the roll soon"; out: red
  "Paper out") with **New roll fitted** (confirm "Fitted a new paper roll?").
- **Print app tray:** amber icon + same text in the menu; menu item **New roll fitted** (calls
  the agent new-roll endpoint with the agent token: `POST /print-jobs/agent/new-roll/ {agent_id}`).
- **Superadmin → shop → Printers card:** "Paper" block: switch **Paper low warning** (on/off),
  **Roll length** (m, placeholder = default), **Warn at** (bills, default 5), live line
  ("Roll 62% used · about 40 bills left · new roll 9 Nov 10:12" or "Sensor: paper low"),
  **New roll fitted** button; a **Printer check** block listing capabilities in plain words
  ("Paper-low sensor: yes / no / not checked", "Cutter: yes", "Cash drawer: none",
  "Paper: 80 mm", "Found on: USB, WiFi 192.168.1.50").

## Printer setup checklist + 1.2.7 extras (agent 1.2.7, 2026-11-10)

The user tests everything tonight as **one build, 1.2.7** (`AGENT_VERSION = "1.2.7"`), which holds
the 1.2.6 sections above plus this one. Every feature here is **optional per printer** (switch in
Superadmin); a printer that lacks the hardware marks it "Not on this printer" and that counts as done.

### Per-printer switches (PrintAgent fields, printer map GET/PUT row, audited `print.map.update`)

```
backup_route_enabled: bool = false      # 1. USB → WiFi same printer
backup_route: { transport: "network", host, port } | null   # picked from capabilities.connections
backup_printer_id: UUID | null          # 4. another PrintAgent of the same shop (≠ self)
self_check_enabled: bool = true         # 3. morning self-check
kot_buzzer: bool = false                # 6. beep after each KOT / KOT_MOVE slip
reprint_last_enabled: bool = true       # 8. tray "Reprint last bill"
```
Shop-level (Tenant, superadmin, `PATCH /ops/tenants/<id>/pos-screen/` style endpoint
`/ops/tenants/<id>/bill-logo/`): `bill_logo` (PNG/JPEG ≤ 300 KB, stored like other uploads),
`bill_logo_enabled: bool = false`.

### 1. USB → WiFi backup (agent)
Heartbeat response += `backup_route` (null when off). When the main route fails **before any
byte was accepted** (USB not found, can't open, 0 bytes written), the agent sends the same slip
over the backup network route (3 s connect). If the main route failed **part-way** (timeout after
some bytes), it does **not** retry anywhere (no double half-bills): job fails as today. Ack
`printed` body += `route: "main" | "backup"`; the server stores it in `PrintJob.device_label`
suffix " (WiFi backup)". Heartbeat `meta.route_ok: { main: bool, backup: bool | null }`.

### 2. Live paper / cover on POS
Staff + ops agent rows += `printer_warning: string` (heartbeat `meta.printer_warning`, ≤ 120).
POS pill: amber "Cover open" / "Paper out" from it (paper state rules above still apply).

### 3. Morning self-check (agent)
First printer check after 05:00 shop-local each day (or at app start if later), when enabled:
sensors + main route + backup route, **no paper used**. Heartbeat `meta.self_check:
{ at, ok: bool, problems: string[] }` (plain words: "Paper low", "Cover open", "WiFi backup not
reachable", "Printer not found"). Tray: notification "Printer check: 1 problem" when not ok.
Server exposes `self_check` on staff/ops agent rows; POS pill shows a problem as amber like a warning.

### 4. Backup printer (server)
When a `bill` / `credit_note` job ends `failed` (agent ack failed, or auto-expired with no
claim) and its printer has `backup_printer_id` whose agent `is_online`, the server queues **one**
copy job routed to the backup agent (new field `PrintJob.backup_of: FK self | null`, never chained:
a copy never makes another copy) with payload `backup_note: "COPY – main printer failed"` printed
as the first line. Audited `print.job.backup { job_id, from_agent, to_agent }`. The cashier's
"not printed" stamp becomes "Printed on <backup name>" when the copy prints (POS print status
reads the latest copy).

### 5. Paper use report
`GET /print-jobs/paper-use/?days=7` (owner/manager) and `GET /ops/tenants/<id>/paper-use/?days=7`:
`[{ agent_id, name, days: [{ date, slips, bills, metres }], rolls_used: number }]` from printed
jobs' `paper_used_mm` (new field `PrintJob.paper_used_mm: int | null`, saved on ack; the roll
counter also uses it). Admin → Printer + Superadmin → Printers: small table "Paper used, last 7 days".

### 6. KOT buzzer (agent)
`kot_buzzer` → after KOT / KOT_MOVE slips append `ESC B 3 2` (beep 3 times). The printer check
gains an optional step "Beep test: did it beep?" (Yes / No / No buzzer) → `capabilities.buzzer`.

### 7. Shop logo on bill
BILL payload += `logo: { url, width_px } | null` (null when off or no logo). The agent downloads
once (cached by URL), converts to 1-bit raster ≤ paper dots (384 for 58 mm, 576 for 80 mm),
prints centred above the shop name (`GS v 0`), adds its height to `paper_used_mm`. Download
failure → bill prints without logo, never fails.

### 8. Reprint last bill from the tray (agent)
The agent keeps the last printed BILL job's payload (memory + status dir). Tray / Printers window
"Reprint last bill" prints it with a big **REPRINT** line on top, then
`POST /print-jobs/agent/reprint-event/ { agent_id, job_id }` → audited `print.agent.reprint_last`
(so owners see every tray reprint in Activity). Off → menu item hidden.

### Setup checklist (server computes, everyone shows)

Staff + ops agent rows, map rows and the heartbeat response += `setup`:
```
Setup {
  all_set: bool               # every step done or na (later never blocks)
  done: int, total: int       # total counts done + todo + na steps (not later)
  steps: [{ key, label, state: "done" | "todo" | "na", hint: string }]
}
```
2026-12-03 (call audit): the `log_upload` and `logo` facts search the shop's whole log /
printed-bill history, and the POS printer pill reads agent rows every 15 s (3 s offline). They
are kept in the cache for `SETUP_TICKS_TTL` (10 min) per shop + set of printers
(`printer_health._setup_ticks`, key under a per-shop version `mm:pj:ticksv:<tenant>`), and
`forget_setup_ticks` drops them when a log is saved (on commit) or a bill with a logo is acked
printed. Cache down → searched every time, as before.

Steps (key → done when … / na when …):
- `connected` → app seen in the last 24 h.
- `prints` → mode `set` or `nothing` (todo while `default` "not set up yet").
- `paper_width` → `paper_mm` set by superadmin or `capabilities.paper_mm`.
- `sensors` → `capabilities.checked_at` set.
- `cutter` → capabilities.cutter yes / na when "no".
- `drawer` → only when it prints Bills; done when cash_drawer on and capabilities.drawer yes; na when drawer "no" or the branch drawer is off.
- `paper_low` → enabled with (sensor near_end or roll length known/default) or switched off on purpose (na).
- `backup_route` → na when no network connection found; done when enabled with a route; todo when a WiFi route exists but is off (hint "This printer also has WiFi: turn on backup").
- `backup_printer` → na when the shop has one printer; done when set; todo otherwise (hint).
- `buzzer` → only for KOT printers; done when capabilities.buzzer known (yes/no), na for bill-only.
- `logo` → na when shop logo off; done when on and the printer printed a bill since.
- `log_upload` → a PrintAgentLog exists from this agent (hint "Press Get log once to test").
- `self_check` → last self_check today ok (todo with its problems as hint) / na when switched off.

UI: **Superadmin** card top: "All set" (green) or "Setup 6 of 9 · 1 to do" + bar; list of steps
(green Done / amber To do + hint / grey Not on this printer); shop list chip "Printers: all set" /
"2 to do". **Print app window**: same list per printer, To do steps have a **Do it** button that
opens the matching check step / setting. **Admin → Printer**: read-only list.

### Server details (backend, 2026-11-10)

Filled in where the sections above left a choice; the print app and web follow these.

- **Backup copy routing:** `PrintJob.for_agent` (agent_id, "" = normal station routing). A copy
  has `station: null`, `for_agent: <backup agent_id>`, `backup_of: <original id>`; only that
  app claims it (also when it is set to print nothing). Job rows (`GET /print-jobs/`, ack
  answer) += `paper_used_mm`, `backup_of: id | null`, `backup_job: { id, status, agent_name } |
  null` (the copy of this bill / credit note; `agent_name` = the backup's device label or
  agent_id). The failed job's printer: the app that claimed it, else (auto-expired, never
  claimed) the printer whose stations take the job's station, else a catch-all printer.
- **Setup:** `done` counts done **and** na steps (`done + to-do = total`, so "Setup 8 of 9 ·
  1 to do"). `drawer` is left out for a printer that prints no bills; `buzzer` is done for
  `capabilities.buzzer` `yes` / `no` / `none`, na when it prints no KOT; `logo` is also na on a
  printer that prints no bills; `paper_low` is done when on and the sensor said near-end, a roll
  length is set or the paper width is known; `self_check` with no check today → to do "Waiting
  for today's printer check."; a catch-all printer counts as printing bills and KOT.
- **Map PUT switches:** `backup_route` must be one of `capabilities.connections` network
  entries (address `host[:port]`, port default 9100) or the saved route; `backup_route_enabled:
  true` needs a route; `backup_printer_id` another printer of the shop. Audit
  `print.map.update` += `printer_settings: { agent_id: { field: [before, after] } }`.
- **New roll answers:** staff → the staff agent row; ops → the ops agent row; agent
  `POST /print-jobs/agent/new-roll/` → `{ agent_id, paper }` (404 unknown agent, 403 staff).
  Audit `source`: `staff` | `superadmin` | `agent` | `sensor`.
- **Reprint event:** 201 `{ recorded: true }`; 404 when the job is not a BILL of this shop or the
  agent is unknown; 400 bad `job_id`; 403 staff token. Audit payload `{ agent_id, job_id,
  invoice_id, order_id }`.
- **Paper use:** `?days=` 1–31 (default 7, else 400); every day in the range is listed (zeros
  included), shop-local dates; `metres` 2 decimals; `rolls_used` = metres / effective roll length.
- **Bill logo:** `GET|POST|PATCH|DELETE /ops/tenants/<id>/bill-logo/` → `{ bill_logo_url |
  null, bill_logo_enabled, width_px | null }` (absolute URL under `/media/`, served without
  auth). POST multipart file field `logo` (`image` also accepted; PNG / JPEG ≤ 300 KB; a
  new file name per upload); PATCH `{ bill_logo_enabled }` (true without a logo → 400); DELETE
  removes it and turns it off. Audited `print.bill_logo.update`. The BILL payload stores a
  relative `logo.url`; the agent poll answer makes it absolute.
- **Shop list:** `print_agents_summary.setup_todo: int | null` = to-do steps across the shop's
  printers (0 = all set, null = no printer); computed for the whole list in a fixed number of
  queries.
- **Same transaction:** the backup copy is queued in the transaction that marks the original
  `failed` (failed ack and auto-expire), so a job row never reads failed without `backup_job`
  when a copy was due.
