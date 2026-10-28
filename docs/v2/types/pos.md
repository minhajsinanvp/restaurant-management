# POS types — MeelMate ERP V2

Staff floor / take-order client. Consumes Core auth, Tables, Catalog, Orders, Billing.

Feature key: `billing.pos`

## Client

```
PosApp {
  package: "pos/"          # Next.js App Router PWA (online-first slice)
  api_base: string         # e.g. http://127.0.0.1:8000/api/v1
  tenant_slug: string      # X-Tenant-Slug on every call
  auth_token: string       # DRF Token (Authorization: Token …)
}
```

## Auth (API)

```
POST /api/v1/auth/login/
  headers: X-Tenant-Slug
  body: { username | email, password }
  → { token, user: { id, username, email, role } }

POST /api/v1/auth/logout/   # auth required — deletes token
GET  /api/v1/auth/me/       # auth required — current user + tenant summary
POST /api/v1/auth/password/ # self-serve — see auth.md
```

Login resolves shop handle `login_name`; Django key is `{slug}__{login_name}`. Email still accepted.

## Screens (slice 1)

1. **Login** — on `{slug}.meelmate.in`: username + password (slug from Host). On apex `meelmate.in/pos/login`: shop code + username + password, then handoff to cafe origin. API still gets `X-Tenant-Slug`.
2. **Floor** — `GET /tables/floor/` tiles (free / occupied / reserved / blocked)
3. **Ticket** — open or create order for a table; add catalog lines (optional seat); send-kitchen; split bill by seat/lines → split pay → close when due = 0
4. **Account** — change own password

## Screens (slice 2)

- Pay method: `cash` | `upi` | `card` (manual UPI/card record)
- Cancel ticket (releases table)
- Fire-new: send kitchen again when pending lines exist after first fire

## Screens (takeaway)

- Floor **New takeaway** → `POST /orders/` without `table_id`
- Active takeaway tiles → `/ticket/[orderId]`
- Offline takeaway queues; opens ticket after sync (same as tables)
- Types: `docs/v2/types/takeaway.md`

## Screens (Quick bill)

- `/pos/counter`: counter mode — tap items, **Cash** / **UPI** bills, pays, closes and prints in
  one call; **Print bill · pay later** + **Unpaid bills**; **Open as ticket**. `/pos` and login
  open it when the device last used it or the shop has no Tables. Types: `quick-bill.md`

## Counter ticket (2026-10-24)

A shop without tables and kitchen (the `counter` preset, e.g. Mazak) reaches `/pos/ticket/<id>` only
through Quick bill → **Open as ticket**, for a discount, buyer GSTIN or a part payment. The
ticket hides what needs tables or a kitchen. It decides from the print-gate answer
(`usePosShopShape()` in `lib/pos/printGate.ts`, the same cached `/tenant/me/` +
`/print-jobs/settings/` call as the printer pill).

- **No tables** (`tables.floor` off):
  - Hidden: line check boxes, **Bill selected**, **Bill seat**, the "Check items…" hint, **Move / merge**, the waiter name and "Status: Open". Status shows only when it isn't open, e.g. "Counter · Billed".
  - **Bill all unbilled** becomes a primary **Bill** (F4).
  - The back button is **Back to Quick bill** (`/pos/counter`) for billing roles.
  - Notes drop the seat and table wording.
- **No kitchen** (no `orders.kds`, `print_kot_on_send` off; server `quick_sale.kitchen_in_use`): no **Send kitchen**, and lines don't show pending / preparing. F2 says the shop has no kitchen. Billing pending lines works as before.
- Until the answer loads (or offline), every control shows, as before.

## Screens (variants)

- Ticket: item with **2+** variants → size picker sheet → `POST .../lines/` with `variant_id`
- 0 variants → base price; 1 variant → add that variant directly

## Session storage (browser)

```
localStorage:
  meelmate.pos.tenant_slug
  meelmate.pos.token
  meelmate.pos.user   # JSON snapshot
```

## Ergonomics (Phase 2, 2026-10-17)

Busy-service rules for every POS screen (`web/src/app/pos/**`, `components/pos/**`):

- **Tap targets ≥ 48px** (`--tap` in `app/pos/globals.css`): buttons, chips, qty steppers, the
  line select box (a 48px `<label>` around the checkbox), sheet actions. KDS bumps are 56px.
- **No browser dialogs.** `window.confirm/prompt/alert` are not used anywhere in `web/src`
  (except the print agent's superadmin printer page). Use `ConfirmSheet`, `PromptSheet`,
  `ReasonSheet`, or the promise helper `useConfirmDialog()` (`lib/ui/useConfirmDialog.tsx`):
  focus trap, Esc cancels, Enter clicks the `[data-dialog-primary]` button, focus returns to the
  opener, destructive confirms are red and start focus on Cancel. Phones get bottom sheets.
- **Layouts:** 1280×800 landscape = category rail · menu · check. ≤ 860px (portrait tablet,
  phone) = single column plus a sticky bottom **dock** (`.pos-dock`): floor → Refresh + New
  takeaway; ticket → "n items · total" (jumps to the check) + one contextual primary action
  (Send kitchen → Bill → Pay due · close / Close bill). ≤ 480px = phone tweaks (2-col tables and
  menu, compact topbar grid). No page-level horizontal scroll.
- **States:** loading / empty / error / offline on floor, ticket and KDS. API errors already carry
  `(Ref: <request_id>)` from `lib/apiCore.ts`.

### Keyboard shortcuts (desktop cashiers)

Source of truth: `POS_SHORTCUT_HELP` in `web/src/lib/ui/shortcuts.ts` (rendered by `?`).

| Key | Action | Where |
|---|---|---|
| `/` | Focus + select menu search | Ticket |
| `Enter` (in search) | Open the first matching item | Ticket |
| `F2` | Send to kitchen (the new lines) | Ticket |
| `F4` | Print bill, pay later (while ticking items: Bill selected) — quick-bill.md § Table bill panel | Ticket |
| `F8` | Cash: bill, pay and close (Close bill when paid in full) | Ticket |
| `F9` | UPI: bill, pay and close | Ticket |
| `F6` / `F7` | Discount sheet / Split pay sheet | Ticket |
| `F9` | New takeaway. Roles that can bill: opens Quick bill with Takeaway on (quick-bill.md) | Floor |
| `1`–`9`, `+`, `−` | Set / change quantity | Add-item sheet |
| `Enter` | Primary action of the open sheet | Any sheet |
| `Esc` | Close the top sheet (search: clear text) | Any sheet |
| `?` or `F1` | Shortcut help overlay | Floor, Ticket, Quick bill |
| `F8` / `F9` | Cash / UPI: bill, pay and print (`QUICK_KEYS`) | Quick bill |
| `F4` | Print bill, take payment later | Quick bill |
| `Enter` (in search) | Add the first match and clear the search | Quick bill |

Rules: never with Ctrl/Cmd/Alt; plain keys (`/`, `?`) are ignored while typing in a field,
F-keys work from fields; all page shortcuts stand down while a sheet is open; a held key does
not auto-repeat. If the action isn't available the POS says why (e.g. "Nothing new to send").
Buttons show the key as a hint only on devices with a fine pointer.

### Polling

`usePolling` (`lib/ui/usePolling.ts`) — never overlapping, visibility-aware:

| Screen | Visible | Hidden tab | On return |
|---|---|---|---|
| Floor | 8 s | paused | refresh at once |
| Ticket | 15 s soft refresh (keeps selection and the bill form; skipped while busy/offline; dropped if it raced a local change) | paused | refresh at once |
| KDS | 4 s | 15 s (chime still works) | refresh at once |

### Offline guard: fired lines

Lowering the qty of — or voiding — a line already sent to the kitchen needs a reason + manager
PIN (`void_line`), which can't be replayed from the outbox. Offline, the ticket **blocks** it
with a clear message instead of queueing. When send-kitchen is queued offline, the ticket marks
its pending lines as `preparing` locally so a later cut takes the blocked path.

## Offline (later)

Dexie queue + `apps.sync` ingest. **Landed:** see `docs/v2/types/offline.md` (cache, outbox, ReadyTicket, queue UI, pay/close queue).

## Out of this slice

- KDS display app, print agent (ESC/POS), split bill, Dexie offline
- Receipt browser preview: see `docs/v2/types/receipt.md`
