# Software-first roadmap — MeelMate ERP V2

**Rule:** Ship cafe ops in software. **No printer agent / biometric device** required until hardware exists.

Hardware integration must **plug into** existing modules via stable contracts below — not rewrite POS/billing/orders.

## Hardware deferred (do not block on)

| Concern | Until | Contract already in code/docs |
|---------|-------|-------------------------------|
| Thermal print | USB + Bluetooth agent (`print-agent/`) | `PrintJob` + `hardware.print` + tenant print prefs |
| Biometric HR | Device + vendor API | `User.biometric_ref` + `hr.biometric` feature key |
| Browser print | Always OK as preview | POS `/receipt/` + `window.print` |

## Ready hooks (landed)

- **Tenant:** `print_bill_on_close`, `print_kot_on_send` (bool) — agent later respects these
- **PrintJob:** queue rows on bill close / kitchen send; agent polls ack later
- **User.biometric_ref:** empty string until device enroll maps external id
- **OrderLine.seat** + **OrderLine.invoice** — split bill by seat/items (`split-bill.md`)
- **PlanFeature keys:** `hardware.print`, `hr.biometric` (register when needed; gate agent/device APIs)

## Software backlog (no hardware)

Recommended order:

1. ~~**Split bill by seat / items**~~ — done (`docs/v2/types/split-bill.md`)
2. ~~**Void line + reason**~~ — done (`docs/v2/types/void-line.md`)
3. ~~**Discounts / service charge** on invoice~~ — done (`docs/v2/types/discounts.md`)
4. ~~**Tax profile** (GST slabs) instead of hardcode 5%~~ — done (`docs/v2/types/tax-profile.md`)
5. ~~**Staff shifts** (clock in/out in software — biometric later attaches to same shift)~~ — done (`docs/v2/types/staff-shifts.md`)
6. ~~**Reservations UI** (model exists)~~ — done (`docs/v2/types/reservations.md`)
6b. ~~**Reservation hold + POS block + soft capacity**~~ — done (±15 min grace)
7. ~~**Waste logging** (inventory adjust already has waste kind)~~ — done (`docs/v2/types/waste.md`)
8. ~~**Tips / overpay** on payment~~ — done (`docs/v2/types/tips.md`)
9. ~~**Multi-branch** (branch_id nullable)~~ — done (`docs/v2/types/branches.md`)
10. ~~**Reporting v2** (branch-aware + tips/voids/shifts)~~ — done (`docs/v2/types/reporting.md`)
11. ~~**Stock receive / purchase**~~ — done (`docs/v2/types/stock-receive.md`)
12. ~~**Inter-branch stock transfer**~~ — done (`docs/v2/types/stock-transfer.md`)
13. ~~**Print agent (USB ESC/POS)**~~ — done (`print-agent/`, `docs/v2/types/print-agent.md`)
14. ~~**Supplier master**~~ — done (`docs/v2/types/suppliers.md`)
15. ~~**Purchase orders**~~ — done (`docs/v2/types/purchase-orders.md`)
16. ~~**Offline harden**~~ — done (`docs/v2/types/offline.md` — ReadyTicket, queue UI, pay/close queue)

### Deferred (need hardware / other OS)

| Item | Why deferred |
|------|----------------|
| **Print-agent Windows `.exe`** | Needs Windows (or Win CI/VM) to build + USB printer to verify — **noted for later** |
| **Print-agent Linux binary** | Needs Linux builder + printer lab |
| **Bluetooth print polish** | Optional; USB preferred |
| ~~**Biometric / AttendanceEvent**~~ | Done 2026-10-24 for eSSL / ZKTeco push (`biometric.md`) |

### Next software candidates (no printer / biometric)

Recommended order:

1. ~~**Offline bill-create**~~ — done (`offline.md` — provisional invoice + `order.bill` client_uuid)
2. ~~**Trial onboarding checklist**~~ — done (`docs/v2/types/onboarding.md`)
3. ~~**Low-stock alerts**~~ — done (`docs/v2/types/low-stock-alerts.md` — banner + day report + email stub)
4. **Food cost / recipe costing** — sell price vs recipe cost on catalog
5. **Expenses** — simple cafe expense log (rent, gas, misc) for P&L beside sales
6. **Customer / loyalty** (light) — phone + points; QR self-order later
7. **SaaS billing** — Razorpay trial→paid, plan flip via `PlanFeature`
8. **PWA install** — service worker for POS install-to-home-screen

Biometric and Windows print agent stay out of this queue until hardware/OS is available.

## When hardware arrives

1. ~~**Print agent** (cafe PC): poll pending jobs, ESC/POS, ack~~ — USB landed in `print-agent/` (macOS binary landed)
2. **Windows print-agent binary** (build on Windows / CI) — later
3. **Bluetooth transport** on same agent (optional)
4. **Biometric:** set `User.biometric_ref`, write `AttendanceEvent` (future app) keyed by that ref — no User PK rewrite

Do **not** call printer from browser or cloud over USB.
