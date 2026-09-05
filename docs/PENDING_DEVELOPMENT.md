# OrderMate — Pending development

Ops-speed roadmap for web admin, serve board, and staff mobile. Prioritize shop floor loop (order → kitchen → pass → table → bill) before guest/QR features.

## P0 — speed blockers

| Item | Why | Surfaces |
|------|-----|----------|
| **Realtime push (WS/SSE)** | Live UIs poll every 4–5s; kitchen→server lag | Backend + web + mobile |
| **Real thermal print** | `PrintJob` / printer CRUD exist; `test_print` is a stub | Backend `printing` |
| **Line-item cook/serve status** | Whole-order status blocks partial ready/serve at pass | Orders model + kitchen/serve UI |

## P1 — faster shops

| Item | Why |
|------|-----|
| **Station routing** | Kitchen / bar / tandoor share one board |
| **Offline order queue** | Floor WiFi drops kill place-order |
| **Cashier / bill close** | Close is admin-only today; walk to back office |
| **SLA timers + sound** | Late tickets invisible until someone looks |
| **Favourites one-tap / copy last order** | Repeat SKUs dominate cafe tickets |

## Core missing modules

| Module | Impact | Notes |
|--------|--------|-------|
| Modifiers / variants (size, spice, add-ons) | High | Staff abuse notes field |
| Kitchen print + station KDS | High | Print path stub |
| Line-item lifecycle | High | Order-level statuses only |
| Realtime sync | High | HTTP poll only |
| Inventory / 86 broadcast | Med | `available` flag; no push |
| GST invoice / guest bill print | Med | GSTIN in settings; no formal bill |
| Split / partial payment | Med | One `Payment` per order |
| Cash tender + change on close | Done | Optional denominations / cash given + balance on Billing + dashboard |
| Void / comp with reason | Med | Leakage + audit |
| Date-range / Z / shift reports | Med | `/reports/today` only |
| Reservations / waitlist | Low–Med | Walk-in tables only |
| QR / guest self-order | Low | After staff loop is fast |
| Multi-outlet HQ rollup | Low | Tenants exist; no chain dash |

## Suggested build order

1. Print + realtime  
2. Line-item status  
3. Stations  
4. Cashier / bill  
5. Offline queue  
6. Modifiers  
7. Reports / Z  
8. Waitlist (later)

Skip guest QR and HQ dash until floor sync is near-instant and kitchen has paper or bump-bar KDS.

## Already solid — keep

- Staff duties: Floor / Server / Kitchen  
- Serve boards (web server board, mobile SERVER) — no prices
- Table groups + floor designer  
- Favourites + ask-guest follow-up  
- Soft-delete (`is_active`)  
- Multi-tenant + superadmin  

## Related

- Staff / admin logins: ask your restaurant admin (not listed in the product UI)  
- Deploy: [infra/deploy-ordermate.sh](../infra/deploy-ordermate.sh)
