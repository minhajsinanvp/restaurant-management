# KDS types — MeelMate ERP V2

Kitchen display for line bumps. Depends on Core auth + Orders.

Feature key: `orders.kds`

## Client

```
KdsApp {
  package: "kds/"          # Next.js App Router
  port_dev: 3002           # POS 3000 · admin 3001 · KDS 3002
  api_base: string
  tenant_slug: string
  auth_token: string
}
```

## Screens (slice 1)

1. **Login** — on `{slug}.meelmate.in/kds`: username + password. On apex: shop code + username + password
2. **Board** — poll `GET /api/v1/orders/kds/`
   - Ticket cards: table + order number + active lines
   - Line `modifiers: string[]` — option names in snapshot order (`modifiers.md`; `/orders/` lines carry
     the full snapshot objects instead). Shown under the item, one per row.
   - Bump line: `POST /api/v1/orders/lines/<id>/status/` `{ status }`
   - Flow: `preparing` → `ready` → `served` (forward-only; see below)
   - Hide `void` / ignore already `served` on board (optional show served dimmed)
   - **Tickets stay until served.** The queue returns every non-cancelled order that has a fired line
     (`preparing` / `ready`), **regardless of bill status** — plus `in_kitchen`/`ready` orders. A pay-first
     café's ticket (bill closed → order `billed`) stays on the board until each line is bumped to `served`
     or voided. The board labels a billed order "paid".
   - Line bumps are allowed on `billed` orders; only `cancelled` orders refuse (`400 order_error`).
3. **Account** — self-serve change password (`/auth/password/`)

## Session

```
localStorage:
  meelmate.kds.tenant_slug
  meelmate.kds.token
  meelmate.kds.user
```

## Forward-only bumps (2026-10-17)

`POST /api/v1/orders/lines/<id>/status/` `{ status }` follows `pending → preparing → ready → served`
(`orders.services.set_line_status`):

| Move | Kitchen / floor roles | Owner / manager |
|---|---|---|
| Same status again (double tap, retry) | `200`, no-op | `200`, no-op |
| Forward, any number of steps | ✅ | ✅ |
| Back one step: `served → ready`, `ready → preparing` | ❌ `400 order_error` | ✅ **recall**, audited `order.line.recall` (`from`, `to`) |
| Back two+ steps, or back to `pending` (would re-fire the KOT) | ❌ | ❌ |
| `void` | use `/lines/<id>/void/` | same |

The current status is read under a row lock, so a stale second screen can't move a line back.
Error message for kitchen: "Kitchen bumps are forward-only (line is ready); a manager can recall one step".

**UI:** lines only show the next forward bump ("Mark ready" / "Mark served"). `pending` lines
(added on the POS, not fired) show "not fired", dimmed, with no bump. Owner/manager on the KDS
also get **Recall** on `ready` lines and an **Undo** on the last-bump toast (8 s); kitchen staff
see "Mis-tap? A manager can recall it."

## Alerts (2026-10-17)

- **Chime** via Web Audio (`lib/ui/chime.ts`, no audio files): rising three notes for a **new
  ticket**, double beep for **ADD-ON** lines (newly fired lines on a ticket already on the board).
  At most one chime per 2.5 s; a poll with both plays the new-ticket chime.
- **Autoplay:** audio unlocks on the first tap/key anywhere; until then the topbar shows "Tap to
  enable sound" (also plays a test chime).
- **Mute** switch persisted per device: `localStorage["meelmate.kds.sound_muted"] = "1"`.
- **Visual flash** (8 s): new ticket cards get a yellow ring + "New" badge, add-on lines a red tint +
  "Add-on" badge; static (no animation) under `prefers-reduced-motion`. Screen readers get an
  `aria-live` announcement ("New ticket ORD-0012 · T3").
- **No alert storm:** the first successful poll after load only records what's on the board.
- Logic: `lib/ui/kitchenAlerts.ts` (`diffKitchenQueue`, pure + tested), `lib/ui/useKitchenAlerts.ts`.

## Polling

Visible tab: every 4 s. Hidden tab: every 15 s (keeps the chime working in the background).
Back to visible: refresh at once. Polls never overlap (`lib/ui/usePolling.ts`; no websocket yet).

## Out of this slice

- Station filters, course firing, print KOT, websocket push
