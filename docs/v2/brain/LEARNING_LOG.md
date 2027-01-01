# MeelMate ERP V2 Learning Log

## 2026-10-04 — Admin sidebar collapse (both modes)

- [DECISION] Keep **both** sidebar modes: expanded labeled nav (268px) and compact icon rail (72px).
- Toggle at bottom of sidebar; preference in `localStorage` key `meelmate.admin.sidebarCollapsed`.
- Collapsed shows hover flyout labels; mobile overlay menu ignores collapse (always labeled grid).

## 2026-10-04 — Admin sidebar wider + inventory plan gate

- Restored labeled admin left nav (`--sidebar-width: 268px`; 240px ≤1200px) — not the 72px icon rail.
- New PlanFeature `inventory.stock`: Stock / Receive / Suppliers / PO / Transfer / Waste + low-stock banner/dashboard bits.
- Presets: **small** = billing + KOT (menu always on, no inventory); **big** = all modules incl. inventory; **custom** = any toggle set — shop admin/nav only shows enabled modules.
- Catalog: `backend/apps/core/plan_modules.py` · `web/src/lib/admin/planModules.ts` · gates `web/src/lib/planGates.ts`.
- Existing big shops need `inventory.stock` enabled (re-save Big or toggle) before inventory menus return.

## 2026-10-04 — AdminDrawer focus steal on typing

- Bug: typing in drawer inputs (e.g. Add stock item → "beef") moved focus to Close.
- Cause: `AdminDrawer` `useEffect` depended on `onClose`; unstable parent handlers re-ran the effect each keystroke and focused the first focusable (header Close).
- Fix: effect depends only on `open`; `onClose` via ref for Escape; auto-focus prefers input/select/textarea over buttons.

## 2026-10-04 — React Native POS Phase 5 pricing

- Mobile ticket open-bill panel: discount + service charge via `POST .../pricing/`.
- Runbook: `meelmate-app/docs/PHASE5.md`.

## 2026-10-04 — React Native POS Phase 4 receipt

- After pay+close → Receipt (`GET /billing/invoices/<id>/receipt/`) with share + back to floor.
- Runbook: `meelmate-app/docs/PHASE4.md`.

## 2026-10-04 — Waiters can create bills (shop setting)

- `Tenant.waiters_can_bill` default **True**. Admin → Staff toggle; `GET/PATCH /tenant/settings/`.
- Enforced on order bill + invoice pay/close/pricing/discard (`403 bill_forbidden` for waiters when off).
- Types: `docs/v2/types/pos-permissions.md`. Web + mobile POS hide bill/pay for blocked waiters.

## 2026-10-04 — React Native POS Phase 3 ticket (meelmate-app)

- Full ticket: catalog add (+ variant qty / seat), line qty/void, send kitchen, bill all, pay cash|upi|card + close, cancel.
- Online-first; no offline queue / receipt / discount UI yet. Runbook: `meelmate-app/docs/PHASE3.md`.

## 2026-10-04 — React Native POS Phase 2 floor (meelmate-app)

- After login: Floor screen — tables grid, takeaway, reservations, branch picker, clock in/out, poll.
- Tap table/takeaway opens Ticket. Runbook: `meelmate-app/docs/PHASE2.md`.

## 2026-10-04 — React Native POS Phase 1 (meelmate-app)

- Sibling bare RN app (no Expo) in `meelmate-app/`: shop resolve + staff login + session stub.
- Main build: Android flavor `hub`, enter shop code (`in.meelmate.pos`). White-label: flavor `shop`, bake `SHOP_CODE` → `in.meelmate.pos.<slug>` (flavor cannot be named `main` — clashes with `src/main`).
- Same API as web POS: `GET /public/shops/<slug>/`, `POST /auth/login/` + `X-Tenant-Slug`, gate `billing.pos` via `/tenant/me/`.
- Types: `docs/v2/types/pos-mobile.md`. Runbook: `meelmate-app/docs/PHASE1.md`.

## 2026-10-03 — Admin ↔ POS header switch (same token)

- Admin topbar **POS** opens POS floor in a new tab (handoff / shared local session). Shown when `billing.pos` on.
- POS floor/account **Admin** (owner/manager only) opens `/admin/dashboard` in a new tab.
- Helper: `web/src/lib/surfaceHandoff.ts`.

## 2026-10-03 — Separate shop dashboard (`/admin/dashboard`)

- Dedicated card dashboard: sales today, 7-day sales, tax, tips, cash/UPI/card, open orders, tables, low stock, shifts, voids.
- Panels: top items (cards) + recent closed bills + low-stock watch + quick links.
- `/admin` = setup checklist; redirects to dashboard when setup done/dismissed.
- Nav: Dashboard → `/admin/dashboard`, Setup → `/admin`. Component: `ShopDashboard.tsx`.

## 2026-10-03 — Shop view: clickable URL + Details/Modules tabs

- Superadmin shop detail: shop URL is a clickable link (toolbar + details + share Link row).
- Actions stay in the top toolbar; **Shop details** / **Modules** are `AdminTabs` to avoid long scroll stacks.

## 2026-10-03 — Owner password from shop code (not random soup)

- `generate_owner_password(seed=slug)` → alternating case from shop code + 2–3 woven specials + 4 digits (`codesap-cafe` → `Co@De#Sa$PcAfE4827`).
- Used on create + owner-password reset when password omitted.

## 2026-10-03 — Shop detail edit + client share (WhatsApp)

- `PATCH /ops/tenants/<id>/` edits name, slug/subdomain, status, owner username, optional owner email, trial days.
- Owner email is optional on create and edit (blank clears). Username required; often matches shop code.
- Slug rename rewrites `{slug}__{login_name}` Django usernames + `shop_<slug>` plan code.
- Shop detail: editable details panel; share panel with per-line copy, copy-all, WhatsApp template (link + shop code + username + password).
- Docs: `docs/v2/types/ops-admin.md`.

## 2026-10-03 — Ops shop preview (login as cafe user)

- Superadmin shop detail: **Preview as admin / POS / KDS** → `POST /ops/tenants/<id>/preview/`.
- Returns that shop user’s auth token; redirects via tenant handoff (or local session).
- Role pick: admin→owner/manager; POS→cashier/waiter/owner; KDS→kitchen/owner.
- Docs: `docs/v2/types/ops-shop-preview.md`. Does not reset passwords.

## 2026-10-03 — Plan modules gate shop UI + POS/KDS login

- Disabling a module in Superadmin now hides matching shop surfaces (not only PlanFeature rows).
- Admin nav + print badge filtered via `/tenant/me/` features; gated deep links → `/admin`.
- POS needs `billing.pos`; KDS needs `orders.kds` — host login uses `GET /public/shops/<slug>/` `features`; apex checks after login.
- Onboarding drops tables / first-sale steps when those modules are off.
- Mapping: `docs/v2/types/plan-modules.md` · helpers `web/src/lib/planGates.ts`.

## 2026-10-03 — Shop view = standard layout (no modules offcanvas)

- `/superadmin/shops/[id]`: shop actions in top `admin-panel-head` / `admin-panel-actions` (open admin, printer, reset password, load/clear demo).
- Modules & trial are a second panel below with inline checklist toggles + Save — not `AdminDrawer`.
- Shop directory cards use labeled **Detail** action (same pattern as other list modules).

## 2026-10-03 — Superadmin workbench = shop admin shell

- `OpsShell` = `AdminShell mode="ops"` (same DOM/CSS: sidebar, topbar, page heading, entity cards, drawers, empty states).
- Routes: `/superadmin` overview, `/superadmin/shops`, `/shops/new`, `/shops/[id]` detail, `/enquiries`, `/printer`.
- Nav groups: Overview · Shops · Leads · Hardware (not cafe admin modules).

## 2026-10-03 — Superadmin login + plan modules + custom trial days

- Superadmin login matches shop admin: `AdminLoginLayout` `storyMode="simple"`.
- Each cafe gets its own Plan (`shop_<slug>`); shared `pro_trial` is forked on first feature edit.
- Module catalog + cascade in `backend/apps/core/plan_modules.py` / `docs/v2/types/plan-modules.md`.
- Presets: **small** = `billing.pos` + `orders.kds`; **big** = small + tables, inventory, branches, print, biometric.
- Disable parent → dependents off; enable child → parents on.
- Trial default 14 days; ops `trial_days` (1–365) on create and `PATCH /ops/tenants/<id>/`.
- Superadmin UI: Small/Big buttons, module checklist, trial field; per-shop Modules editor.

## 2026-10-03 — Merge workflow: foundation OK, staging user-only

- Agent may land work on `v2/foundation` (push OK).
- Staging: provide GitLab MR link only; user merges. Never agent-merge `staging`.
- Create MR: https://gitlab.com/minhajsinan/meelmate/-/merge_requests/new?merge_request%5Bsource_branch%5D=v2/foundation&merge_request%5Btarget_branch%5D=staging
- As of this note: `staging` already includes latest `v2/foundation` (`1dd2416`); nothing pending.

## 2026-10-03 — GitLab CI: foundation MR + staging deploy

- `.gitlab-ci.yml`: push `v2/foundation` → `open_mr_to_staging` (needs `GITLAB_TOKEN`); merge `staging` → `deploy_staging` on droplet shell runner tag `meelmate`.
- Scripts: `scripts/ci/open_mr_to_staging.sh`, `scripts/ci/deploy_staging.sh`. Docs: `docs/v2/deploy/CI_CD.md`.
- Live path on server: `/home/meelmate/code` on branch `staging`.
- **Runner setup deferred** (slow SSH) — full checklist in `CI_CD.md`. Token = `glrt-…` from Settings → CI/CD → Runners → New project runner.

## 2026-10-03 — Hub landing = enquiry + shop admin login

- `meelmate.in` `/` no longer shows POS/KDS/Admin/Superadmin launcher cards.
- Hub: enquiry form (desired shop code) + “Already have a shop?” → `/admin/login`.
- Admin login: shop code + credentials only; removed Superadmin promo link; story panel without illustration/feature cards (`storyMode="simple"`).
- Superadmin remains at `/superadmin/login` for MeelMate staff (not advertised on hub).

## 2026-10-03 — MCP brain-meelmate wired

- Global Cursor MCP `brain-meelmate` → `~/.cursor/project-brain/brain-meelmate.jsonl` (same `@modelcontextprotocol/server-memory` pattern as brain-dopa).
- Seeded entities: Project, Architecture, Tiers, Core, Learning Log, Access, FileBrain.
- Agents use `user-brain-meelmate` (`search_nodes` / `open_nodes` / `add_observations`); file mirror remains `docs/v2/brain/` when MCP offline.
- Rule: `.cursor/rules/mcp-brain-v2.mdc` + requestable `~/.cursor/rules/meelmate-brain.mdc`.

## 2026-10-03 — Brain refresh from live repo

- Corrected Architecture: **installed** apps vs later (`notifications`/`subscriptions`/`hr`/`biometric` not installed; waste under inventory; `reporting` has no models).
- PROJECT.md frontend path fixed to `web/` (was stale `pos/`).
- New MCP entities: Docker, Web, API, PlanFeatures, PrintAgent, Deploy, SoftwareFirst — so agents pull targeted facts instead of whole docs.
- Noted deploy doc lag: `TEST_DROPLET.md` still says `git pull origin staging` while V2 work is on `v2/foundation`.

## 2026-09-29 — Web fonts self-hosted for Docker builds

- Replaced `next/font/google` with `@fontsource/*` in POS/KDS/Admin/Superadmin layouts.
- Avoids flaky Docker `npm run build` failures when Google Fonts is unreachable.

## 2026-09-29 — POS ticket browse layout

- Ticket `/pos/ticket/[orderId]`: category rail + search + 3-col tap tiles + sticky check (replaces flat Add list).
- Loads `/catalog/categories/` for rail order/images; item `image_url` on tiles when present.

## 2026-10-03 — Enquiry: phone required, email optional

- Form order: name → phone (required) → email (optional) → message.
- API requires `phone`; `email` optional. Model: `email` blank, `phone` required.
- Migration: `0013_shopenquiry_phone_required_email_optional`.

## 2026-09-28 — Unknown subdomain → shop enquiry

- Cafe host with no matching `Tenant` shows enquiry form (not login) on admin/POS/KDS.
- Public: `GET /public/shops/<slug>/`, `POST /public/enquiries/`.
- Ops: `GET/PATCH /ops/enquiries/` + Superadmin “New shop enquiries” panel.
- Types: `docs/v2/types/shop-enquiry.md`.

## 2026-09-19 — Print timeout + shop retry queue

- Shop setting `print_job_timeout_seconds` (default 15): stale pending/printing auto-fail.
- Agent only polls still-eligible jobs — no backlog dump when printer returns.
- Shop Admin → Printer: Failed (retry one/selected/all) + Completed + timeout editor.

## 2026-09-19 — Print token confirm / republish + 12h last seen

- Superadmin → Printer: Confirm locks rotate (read/copy only); Republish modal unlocks for rebuild.
- Shop Admin printer “Last seen” uses 12-hour clock.

## 2026-09-19 — Print tokens superadmin-only

- Shop Admin → Printer: status only (no token UI).
- Superadmin → **Printer** (`/superadmin/printer`): Create / Copy / Rotate per shop.
- Removed shop `GET/POST /print-jobs/agent/token/`.

## 2026-09-19 — Print token in Django admin + ops

- Django admin Tenant: view `print_agent_token`, actions Mint / Rotate.
- Superadmin ops: token on shop create + Copy / Mint / Rotate per shop.

## 2026-09-19 — Shop print-agent developer token

- Cafe agent no longer uses staff DRF `Token` (password / re-login churn).
- `Tenant.print_agent_token` (64 hex) + `Authorization: PrintAgent <token>`.
- Admin `/admin/printer`: view / copy / rotate; agent `config.yaml` uses that value.

## 2026-09-19 — Admin printer live badge

- Shop Admin: topbar **Printer live / offline** badge + `/admin/printer` page polls `GET /print-jobs/agents/` (`is_online`).
- Types: `print-agent.md`.

## 2026-09-19 — macos/ slimmed to build + config

- Kept only what build/runtime need: source, `build.sh`, `config.yaml`, applescript UI, `requirements.txt`.
- Removed docs / pack_app / install+stop scripts (inlined into applescript + single `build.sh`).

## 2026-09-19 — Print agent = macos/ + windows/ only

- Removed root scripts, cafe/, linux, shared docs at `print-agent/` root.
- Active: `print-agent/macos/` (source + `./build.sh` + app pack).
- Later: `print-agent/windows/` (bats + `build.ps1`; copy source from macos when building).

## 2026-09-19 — Kitchen note max 40 chars

- API / add line / KOT print truncate `kitchen_note` to 40 so remarks stay one slip line.

## 2026-09-19 — KOT layout like cafe ticket

- Header: Kot No + tall order #, tall `Table {label}`.
- Columns: `# Item` | `Qty` only — no Remark column; `kitchen_note` appended as `*note` on the item when set.
- Footer: Total Qty.

## 2026-09-19 — Compact KOT paper use

- KOT: one bold line `KOT  T1 #42`, tighter ESC 3 line spacing, `2x Name`, 2 feeds before cut (no tall header / multi-line table+order).

## 2026-09-19 — USB Access denied on Test Print

- Errno 13 when LaunchAgent still held the printer; Test Print now stops the agent first.
- `usb_transport.py` wraps Access denied with a clear cafe-facing message.

## 2026-09-19 — KOT ESC/POS layout fix

- Double-width `GS ! 0x11` left no extra feed → Order/items overlapped (looked like KOT twice + crooked lines).
- `render.py`: tall header only (`0x01`) + blank line after; wrap long names; bill `_row` helper for parallel columns.

## 2026-09-19 — Mac print agent pack cleaned

- Mac ship path is only `print-agent/macos/` + packed `.app`: config (`macos/config.yaml`), AppleScript UI, install/stop scripts.
- App agent folder: `meelmate-print` + `_internal` + `config.yaml` only (no `.command` / docs / Untitled).
- `macos/config.yaml` gitignored; template is `macos/config.example.yaml`.

## 2026-09-19 — Mac print agent as .app

- Cafe Macs: `print-agent/macos/pack_app.sh` wraps the onedir into `MeelMate Print.app` (AppleScript applet + native dialogs + LaunchAgent).
- Bare bash as `CFBundleExecutable` + `with icon note` failed silently on double-click; applet Mach-O fixes that.
- Ship `dist/MeelMate-Print-Mac.zip`. Pre-fill `Contents/Resources/agent/config.yaml`. First open: right-click → Open.

## 2026-09-19 — Superadmin host fields

- Ops shop list/create returns `shop_code`, `subdomain`, `domain`, `url` separately.
- Superadmin UI labels shop code vs subdomain vs domain vs full URL.

## 2026-09-19 — Tenant wildcard URLs

- Cafe UI: `https://{slug}.meelmate.in` (POS `/pos`, KDS `/kds`, admin `/admin`).
- Login on cafe host: username + password only; slug from Host.
- Apex `meelmate.in` public logins still ask shop code, then hash handoff to cafe origin.
- Django `TenantMiddleware`: Host first, then `X-Tenant-Slug`; reserved labels blocked.
- Caddy: `*.meelmate.in` → web; CORS regex for cafe origins; `ALLOWED_HOSTS` `.meelmate.in`.

## 2026-09-19 — Owner login is username too

- Superadmin create shop: `owner_username` required; `owner_email` optional.
- Owner signs in with username; email still works and is stored.

## 2026-09-19 — Staff login is username

- Cashiers/waiters/kitchen sign in with shop code + **username**, not email.
- `User.login_name` unique per tenant; Django `USERNAME_FIELD` still `{slug}__{login_name}`.
- Email optional on staff create; owner email login still works.
- Demo staff: `cashier` / `kitchen` / `waiter` (`pass12345`).

## 2026-09-19 — Kerala demo pack on new shops

- `seed_kerala_cafe()`: 8 tables, Kerala menu (puttu, fish curry, biryani…), stock, supplier, demo staff `pass12345`.
- Superadmin create shop always seeds; **Load Kerala demo** for existing shops.
- CLI: `manage.py seed_kerala_shop --slug <code>`.

## 2026-09-19 — Root restart scripts

- Removed `scripts/`. Repo root: `backend_restart.sh`, `frontend_restart.sh`, `server_restart.sh`.

## 2026-09-19 — One frontend (`web/`)

- Single Next.js + Docker service `web` :3000.
- Shop: `/pos` `/kds` `/admin`. MeelMate: `/superadmin`.
- Hub `/`. Stop systemd pos/admin/kds; Caddy → `:3000`.
- Legacy `pos/` `admin/` `kds/` packages kept on disk, not the live UI.

## 2026-09-19 — Platform ops (create trial shops)

- Superadmin UI at Admin `/ops/login` (no shop code) — `User.is_superuser`.
- `POST /ops/tenants/` → `provision_trial_tenant` (14-day trial + sample menu + POS features).
- Owner credentials returned once; shop login `/login?slug=&email=`.
- `manage.py bootstrap_ops_admin` — username `meelmate`. Types: `ops-admin.md`.

## 2026-09-19 — Django admin unstyled (white)

- Live `https://api.meelmate.in/admin/login/` HTML OK; `/static/admin/css/base.css` **404**.
- Gunicorn does not serve Django static; WhiteNoise + `collectstatic` in image/entrypoint.
- Rebuild API image after this change; unstyled admin is missing CSS, not a theme toggle.
- Droplet bind-mounts `/home/meelmate/code/backend` → image-only rebuild does nothing if that tree has no WhiteNoise. `docker compose up --build` showed `Built 0.0s` / `Entrypoint=null`. Copy settings + `pip install whitenoise` + `collectstatic` on the host tree.

## 2026-09-19 — Cafe print client (background + auto-start)

- Cafe zip: **Test Print** / **Install & Start** / **Stop** / **Uninstall** (Mac `.command`, Windows `.bat`).
- Mac: LaunchAgent `com.meelmate.print` (`RunAtLoad` + `KeepAlive`) — survives reboot.
- Windows: Task Scheduler `MeelMatePrint` at logon + hidden start.
- Builds use `--noconsole`; docs: `CAFE_INSTALL.md`, `START.txt`, `SHARE.md`.
- Source launchers in `print-agent/cafe/`; copied by `build_macos.sh` / `build_windows.ps1`.

## 2026-09-19 — Universal print agent pack + heartbeat

- Shareable onedir builds: `build_macos.sh` / `build_linux.sh` / `build_windows.ps1` → zip `dist/meelmate-print/` (see `print-agent/SHARE.md`).
- Device changes = edit `config.yaml` only (`transport`, USB ids, BT port) — one agent for all OS.
- Server presence: `PrintAgent` model + `POST /print-jobs/agent/heartbeat/` + `GET /print-jobs/agents/` (`is_online` if `last_seen` ≤ 45s).
- Agent config: `agent_id`, `heartbeat_seconds`; loop pings while polling jobs.
- Types: `print-jobs.md`, `print-agent.md`.

## 2026-09-19 — Print agent Bluetooth (Food Chow)

- CLI `--transport bluetooth|usb|network|auto|dry-run` overrides yaml (test-page + poll).
- Learned from jubail `print_agent/printer.py`: **raw `open(port,'wb')` + write + flush** (no pyserial/baud). Linux uses `/dev/rfcomm0` after `rfcomm bind`; macOS uses `/dev/cu.BlueToothPrinter` + `blueutil` reconnect.
- Also added jubail-style **WiFi TCP :9100** (`network.host` / `--transport network`) — more reliable when printer has LAN.
- Ghost write: cu can accept writes while unlinked; require `bluetooth.address` + linked=1.
- Paper blank with linked=True → flip thermal roll; or use USB/WiFi.
- Types: `print-agent.md`, `print-jobs.md`.

## 2026-09-18 — Low-stock alerts

- Summary API: `GET /inventory/low-stock/summary/` (count + sample names + items).
- Email stub: `POST /inventory/low-stock/notify/` — owner/manager; logs subject/body (`channel=log`, `queued=false`).
- Day report live fields: `low_stock_count`, `low_stock_sample` (branch-scoped like floor snapshots).
- Admin: global shell banner → `/inventory`; Reports floor strip + CSV; Inventory **Email stub** button.
- Types: `docs/v2/types/low-stock-alerts.md`. Real SMTP/WhatsApp deferred to notifications app.

## 2026-09-16 — Trial onboarding checklist

- `GET /api/v1/onboarding/` — live steps: tables, menu, staff, stock (optional), first closed bill.
- `Tenant.onboarding_dismissed_at` + dismiss/restore; Admin home `/` + Setup nav.
- Types: `onboarding.md`. Email reminders / Razorpay still deferred.

## 2026-09-16 — Offline bill-create

- `POST /orders/<id>/bill/` accepts `client_uuid` → `Invoice.client_uuid` (idempotent replay).
- POS offline: provisional invoice (`OFFLINE`, estimate tax); queue `order.bill`.
- Flush rewrites pay/close paths provisional→real id; `invoice-resolved` event refreshes ticket.
- Types: `offline.md`, `orders.md`.

## 2026-09-16 — Roadmap: hardware deferred

- Windows/Linux print-agent binaries + biometric noted **later** (need Win/CI + devices).
- Next software queue without hardware: food cost → expenses → loyalty → SaaS billing → PWA.
- Types/roadmap: `SOFTWARE_FIRST.md`.

## 2026-09-15 — Offline harden (v2)

- ReadyTicket Dexie store — open-after-sync survives leave-floor; floor consumes on mount.
- Banner **Queue** panel: pending/error list, Retry / Dismiss / Retry failed.
- Pay + close bill enqueue when invoice already open; bill-create stays online-only.
- Types: `offline.md` updated.

## 2026-09-15 — Purchase orders

- `PurchaseOrder` + lines; number `PO-0001`; status draft→ordered→partial|received|cancelled.
- Receive against PO via `purchase_order_id`; partial OK; refuse over-receive / off-PO SKUs.
- API: `/inventory/purchase-orders/` (+ order/cancel); Admin `/purchase-orders` + Receive PO picker.
- Types: `purchase-orders.md`.

## 2026-09-09 — Print agent USB (Food Chow)

- Package `print-agent/`: poll `/print-jobs/?status=pending`, render BILL/KOT ESC/POS, USB write, ACK.
- Lab profile HOIN/Food Chow `0456:0808`; `transport: dry-run|usb`; `--test-page` / `--once`.
- Paper reverse = blank (manual); self-test FEED+POWER until status red.
- New printer = config USB ids, not POS rewrite. BT transport deferred.
- Types: `print-agent.md`.

## 2026-09-09 — Print agent Bluetooth (macOS)

- Food Chow SPP `/dev/cu.BlueToothPrinter` baud 9600; PIN 1234; `transport: auto|bluetooth`.
- Ghost write: macOS `write()` OK + ACK while paper blank if serial held open or link half-dead.
- Fix: reopen cu **per job**; optional `bluetooth.address` + `blueutil --connect`.
- Stop agent before Settings pair; USB preferred when cable present.

## 2026-09-15 — Supplier master

- `Supplier` tenant model + CRUD `/inventory/suppliers/`; soft-delete via `is_active`.
- `StockReceive.supplier` optional FK; `supplier_name` snapshot; receive accepts `supplier_id`.
- Admin `/suppliers` + Receive picker. Types: `suppliers.md`. PO: `purchase-orders.md`.

## 2026-09-10 — Print agent client packaging

- Cafe clients will not have Python. Plan: PyInstaller/Nuitka binaries per OS → later pkg/exe/deb + Admin download.
- Keep Python source for lab; USB default for Food Chow; BT later.
- Types: `print-agent.md` distribution section.
- macOS arm64 onedir landed: `print-agent/build_macos.sh` → `dist/meelmate-print/` (Homebrew Python venv; pyenv lacks shared libpython).
- Test droplet plan: `docs/v2/deploy/TEST_DROPLET.md` (`165.22.223.64`) — agent SSH audit-blocked; user deploys.

## 2026-09-09 — Inter-branch stock transfer

- `StockTransfer` + lines; number `XFR-0001`; `transfer_out` / `transfer_in` movements.
- Dest SKU auto-created on target branch; refuse same-branch / insufficient qty.
- `GET/POST /inventory/transfers/`; items `?branch=`; Admin `/transfer`.
- Types: `docs/v2/types/stock-transfer.md`.

## 2026-09-09 — Stock receive / purchase

- `StockReceive` + `StockReceiveLine`; number `RCV-0001`; branch-scoped.
- `POST /inventory/receives/` multi-line → `kind=receive` movements; optional `unit_cost` updates item.
- Admin `/receive`; adjust receive still OK for quick +qty.
- Types: `docs/v2/types/stock-receive.md`.

## 2026-09-09 — Reporting v2 (branch-aware)

- `GET /reporting/day/?branch=all|<id|code>` — explicit scope (not `X-Branch-Id`).
- Adds `tips_total`, `voids_count`/`voids_qty`, `shifts_started`/`shift_hours`/`shifts_open_now`.
- Admin `/reports`: branch picker + panels; CSV includes branch + tips/voids/shifts.
- Types: `docs/v2/types/reporting.md`.

## 2026-09-08 — Multi-branch

- `Branch` under tenant; default `main` on provision; backfill existing rows.
- Ops scoped: tables, reservations, orders, invoices, stock, shifts.
- Header `X-Branch-Id` / `X-Branch-Code`; 2nd branch needs `tenant.branches`.
- Admin `/branches`; session branch for POS/admin API.
- Types: `docs/v2/types/branches.md`.

## 2026-09-06 — Branch cut

- Chose **orphan** `v2/foundation` so v2 does not inherit v1 Django/Next/mobile code.
- Product name stays **MeelMate**; logo copied to `brand/meelmate-logo.png`.
- Architecture knowledge lives in `docs/v2/brain/` until MCP Brain reconnects; entity family is **MeelMate ERP V2** (not OrderMate).

## 2026-09-06 — Why modular monolith

- Small team: microservices add network/deploy/debug cost without load need.
- Strict app boundaries + domain events ≈ maintainability of services without ops tax.
- Peel a module later only if a tenant's load demands it.

## 2026-09-06 — Why shared-schema multi-tenancy

- Many small shops: cheapest ops, easy migrations, SaaS cross-tenant metrics.
- Schema-per-tenant deferred until a client requires compliance isolation.

## 2026-09-06 — Type-system-first workflow

- Explain → write types/contracts → tiny code slice → update brain.
- Prevents “vibe dump” of unknown code; learning stays explicit.

## 2026-09-06 — Sprint 1 foundation landed

- Django modular monolith: `apps.core`, `apps.audit`, `apps.sync`
- `TenantAwareModel`, custom `User` + roles, `Plan`/`PlanFeature` + `HasPlanFeature`
- Correlation ID middleware + JSON logging filter + API envelope
- Sync ingest with `(tenant, client_uuid)` idempotency
- Docker Compose: postgres + redis + api
- Brand: MeelMate logo at `brand/meelmate-logo.png`

## 2026-09-06 — User.username composite

- Django forces `USERNAME_FIELD` globally unique; email alone cannot be unique-per-tenant.
- Pattern: `username = "{tenant.slug}__{email}"`, email unique_together with tenant.

## 2026-09-06 — local_settings.py (not .env)

- Codesap-style: credentials/keys declared in `settings.py`, filled in gitignored `local_settings.py`.
- Docker: mount file; use `HOST=db` / `redis` service names (`local_settings.docker.example.py`).

## 2026-09-06 — Postgres local = production

- Dropped SQLite defaults. Laptop uses Postgres on `127.0.0.1` (Compose `db` or local install).
- Avoids “works on SQLite, breaks on Postgres” surprises at deploy.

## 2026-09-06 — Latest / LTS stack pins

- Django **5.2 LTS**, Python **3.13**, Postgres **18-alpine**, Redis **8-alpine**.
- Policy: `docs/v2/VERSIONS.md`. Drop old local images (`postgres:15`, `redis:7-alpine`).

## 2026-09-06 — Catalog module

- First domain app after Core: Category / MenuItem / MenuItemVariant.
- Prices as Decimal + currency_code; variants hold absolute price.
- Tenant isolation via TenantAwareModel; list APIs need X-Tenant-Slug.
- Trial provision now seeds sample menu (Starters + Mains + biryani variants).

## 2026-09-06 — Inventory module

- StockItem + StockMovement ledger + RecipeComponent → Catalog MenuItem.
- Low-stock = qty_on_hand <= reorder_level.
- `deduct_for_menu_sale` service stub for Billing; refuse negative stock.

## 2026-09-06 — Billing module (Tier-1 core)

- Invoice + lines + Payment methods cash/upi/card (manual UPI — no gateway).
- Simple % tax_rate per line (GST placeholder); totals Decimal.
- Close → `deduct_for_menu_sale`; `client_uuid` for offline idempotency.

## 2026-09-06 — Orders / KDS

- Order lifecycle open → kitchen → ready → billed.
- KDS list; line status updates; `bill` creates Billing invoice from lines.
- Stock still deducts on invoice close, not on send-kitchen.

## 2026-09-06 — Anti-oversell

- Soft-reserve: open order/invoice lines hold recipe qty until bill close.
- Second customer cannot add biryani if first ticket already reserved last portion.
- Items without recipe components still unconstrained.

## 2026-09-06 — Tables module

- Table + Reservation; floor API with current open order.
- Order.table FK; occupy on seat, release when billed (no other active orders).

## 2026-09-06 — POS shell

- Next.js `pos/` online-first: login, floor, ticket.
- DRF Token auth endpoints under `/api/v1/auth/`.
- `bootstrap_pos_demo` seeds democafe + 8 tables for local pilot.

## 2026-09-06 — POS slice 2

- `send-kitchen` fires pending lines only (marks them preparing) → fire-new works.
- `POST .../cancel/` voids lines + frees table.
- POS ticket: cash/UPI/card + optional UPI ref + cancel.

## 2026-09-06 — Thin shop admin

- `admin/` on :3001 — tables + menu create UI for owner/manager.
- Separate localStorage keys from POS so both apps can stay logged in.

## 2026-09-06 — KDS board

- `kds/` on :3002 — kitchen tickets, poll 4s, bump preparing→ready→served.

## 2026-09-06 — Thin day report

- `apps.reporting` day endpoint; tenant TZ date bounds.
- Admin `/reports` shows sales, cash/UPI/card, top items, open tables/orders.

## 2026-09-06 — Receipt preview

- Browser-print slip after POS bill close; same payload later maps to ESC/POS.

## 2026-09-06 — Offline POS slice

- Dexie outbox + cache; prefer offline over print/biometric without hardware.
- Flush replays HTTP then logs to `/sync/transactions/`.

## 2026-09-06 — Offline harden

- One `order.create` per table in outbox; `pendingTables` local hold.
- Floor tile status `pending` + second tap ignored until sync clears hold.

## 2026-09-06 — Staff users

- Owner/manager create staff logins; deactivate without deleting.
- Manager cannot create managers/owners.

## 2026-09-06 — Inventory admin UI

- Thin `/inventory`: create + adjust + recipe link on existing APIs.
- Waste UI always sends negative `qty_delta`; receive always positive.

## 2026-09-08 — Lab thermal printer noted

- FOOD CHOW rebadge of HOIN HOP-H58: ESC/POS, 58mm, USB+BT.
- Print-agent deferred; do not rely on OS/browser print drivers.
- Prefer 80mm for production guest bills; H58 fine for KOT + lab.

## 2026-09-08 — Inventory movement history

- `GET /api/v1/inventory/movements/?stock_item=&kind=&limit=`
- Admin inventory page shows filterable ledger (newest first).

## 2026-09-08 — Catalog edit / soft-delete

- PATCH/DELETE categories + items; DELETE sets `is_active=false` (orders PROTECT hard delete).
- Admin `/menu` Edit + Remove.

## 2026-09-08 — Catalog variants editor

- POST `/items/<id>/variants/`, PATCH/DELETE `/variants/<id>/` (soft).
- Same name after delete reactivates; list prefetch only active variants.
- Admin `/menu` Variants section.

## 2026-09-08 — POS pick-variant

- Ticket: 2+ variants → bottom sheet; posts chosen `variant_id`.
- 0 → base price; 1 → add that variant without sheet.

## 2026-09-08 — Tables edit / soft-delete

- PATCH/DELETE `/tables/<id>/`; DELETE soft; refuses open ticket.
- Same code after remove reactivates; admin Edit + Remove.

## 2026-09-08 — Offline open ticket after sync

- Outbox `open_after_sync` on `order.create`; flush emits order id.
- Floor listens → navigates to `/ticket/<id>`; takeaway offline queue too.

## 2026-09-08 — Day report date + CSV

- Admin `/reports`: change date auto-loads; Today / Yesterday; CSV download.

## 2026-09-08 — Report date range

- `GET /reporting/day/?from=&to=` inclusive (max 93 days); `date_from` / `date_to` in payload.
- Admin: From/To + Last 7 days / This month; CSV name reflects range.
- Open orders / occupied tables remain live snapshot, not historical.

## 2026-09-08 — FY invoice series

- Invoice numbers `YYNN-0001` (India FY Apr–Mar, tenant TZ).
- Sequence resets each FY; `select_for_update` on allocate.

## 2026-09-08 — Split pay

- Many payments per open invoice (cash/UPI/card mix).
- API: `amount_paid` / `amount_due`; refuse overpay; close only when due = 0.
- POS ticket: Open bill → Add pay chunks → Close; shortcut Pay due · close.
- Fix: pay stays enabled after Open bill (order `billed` ≠ invoice closed).

## 2026-09-08 — Staff set-password

- `POST /api/v1/staff/<id>/password/` — owner/manager resets staff login.
- Deletes auth tokens (forces re-login). Cannot reset self or owner; only owner resets managers.
- Admin `/staff` — Set password form under list.

## 2026-09-08 — Self-serve change-password

- `POST /api/v1/auth/password/` `{ current_password, new_password }` → new token.
- Rotates tokens (other devices kicked). Account pages on admin / POS / KDS.
- Types: `docs/v2/types/auth.md`.

## 2026-09-08 — Software-first + hardware hooks

- Policy: finish software modules first; no printer/biometric blockers.
- Roadmap: `docs/v2/brain/SOFTWARE_FIRST.md`.
- Hooks: `PrintJob` queue + API; Tenant print prefs; `User.biometric_ref`; `OrderLine.seat`.
- Enqueue BILL/KOT on close/send-kitchen (jobs stay pending until agent).

## 2026-09-08 — Discard unpaid open bill

- `POST /billing/invoices/<id>/discard/` — void unpaid open invoice; unlink lines.
- POS: Back to floor confirms discard; **Discard bill** button. Re-select seats after.
- Refuse discard if any payment recorded.

## 2026-09-08 — Split bill by seat/items

- `OrderLine.invoice` — partial bills; order `billed` only when all lines billed.
- `POST .../bill/` accepts `line_ids` and/or `seat`; `POST .../lines/<id>/seat/`.
- POS: seat chips on add; checkbox select / Bill seat / Bill all; pay each invoice; remain on ticket if lines left.
- Fix: table frees only after invoices **closed** (not on Open bill).

## 2026-09-08 — Waste logging

- `StockMovement.waste_category` + `POST/GET /inventory/waste/`
- Categories: expired|spoiled|prep|plate|other; cost = qty × unit cost in meta.
- Admin `/waste`; prefer over bare adjust kind=waste.
- Types: `docs/v2/types/waste.md`.

## 2026-09-08 — Reservations hold / soft capacity

- Hold: 15 min before + 15 after `starts_at` (OpenTable-style defaults).
- Walk-in / occupy blocked while booked hold active; Seated frees table for POS.
- Party vs capacity soft warn only (never require match).
- API: `hold_from`, `hold_until`, `capacity_warning`. Types: `reservations.md`.

## 2026-09-08 — Reservations UI

- Status API: seated / cancelled / no_show; cancel frees reserved table.
- List `?from=&to=&status=`. Admin `/reservations` book + manage.
- POS floor “Today’s bookings” strip. Types: `reservations.md`.

## 2026-09-08 — Staff shifts

- `StaffShift` clock-in/out; one open shift per user; `source=manual|biometric`.
- API: `/shifts/clock-in/`, `/shifts/clock-out/`, `/shifts/me/`, `/shifts/?mine=0&open=1`.
- POS floor Clock in/out + Account; Admin `/shifts` on-duty list.
- Types: `docs/v2/types/staff-shifts.md`. Biometric attaches later.

## 2026-09-08 — Tax profile (GST slabs)

- `TaxProfile` on tenant: gst_0/5/12/18 seeded; default gst_5.
- Resolve: item override → default → 5% fallback. `MenuItem.tax_profile`.
- API: `/api/v1/tax-profiles/` + set default. Admin Tax page + menu tax picker.
- Receipt CGST/SGST halves when `split_halves`. Types: `tax-profile.md`.

## 2026-09-08 — Discounts / service charge

- Invoice: discount + service charge (none|percent|fixed); `POST .../pricing/`
- Math: tax on (subtotal − discount + service) via weighted line rate
- Refuse if new total < amount paid. POS open-bill Apply pricing.
- Types: `docs/v2/types/discounts.md`

## 2026-09-08 — Void line + reason

- `POST /orders/lines/<id>/void/` `{ reason }` (min 3); `OrderLine.void_reason`.
- Refuse billed/invoiced lines; status endpoint cannot set void.
- AuditLog `order.line.void`. POS ticket **Void** per line.
- Prefer: void **always** until billed (not gated on kitchen send). UI: red trash icon-only + reason sheet (no `prompt`).

## 2026-09-06 — Takeaway / no-table

- Null `table` + default label `Takeaway`; list via `?no_table=1&active=1`.
- POS floor New takeaway + strip; ticket at `/ticket/[orderId]`.

## 2026-09-28 — Category image upload

- Optional `Category.image` (ImageField); API exposes `image_url`.
- `POST/DELETE /catalog/categories/<id>/image/` — multipart `image`; JPEG/PNG/WebP/GIF ≤2MB.
- Local `MEDIA_ROOT` + `/media/` when DEBUG. Admin Menu: optional file on category form.
- Kerala seed attaches bundled PNGs (`apps/core/seed_assets/categories/`) when image empty.
- Types: `docs/v2/types/catalog.md`. Item images still out of slice.

## 2026-09-28 — Menu item image upload

- Optional `MenuItem.image`; `image_url` on item list/detail.
- `POST/DELETE /catalog/items/<id>/image/` — same rules as category (≤2MB JPEG/PNG/WebP/GIF).
- Admin Menu item form: optional upload + clear; thumbs on item cards.
- Kerala seed: 18 dishes with bundled PNGs (`apps/core/seed_assets/menu-items/`); mirrors under `web/public/brand/menu-item-samples/`.
- Dropped from demo (no approved image): Pazhampori, Masala Peanuts, Kerala matta rice (menu), Sulaimani, Filter coffee, Palada payasam — soft-deactivated on re-seed.
- Seed includes sample **portion prices** (Half/Full, Plain/Masala, etc.) so client demos show how variants look.
- Seed also links **inventory recipes** (menu item → stock qty per sale) for nearly all dishes using demo stock (rice, oil, chicken, fish, coconut).
- Superadmin **Clear Kerala demo** + `POST /ops/tenants/<id>/clear-demo/` + CLI `--clear` soft-clears categories, menu, recipes, tables, stock, demo staff.

## 2026-09-28 — POS add quantity

- Ticket **Add** opens sheet with qty. Multi-size items: **qty per variant** (Half=4, Full=0) — each size independent; Add posts one line per size with qty &gt; 0.
- Plain / single-size items: one shared qty stepper + chips.

## 2026-09-28 — Shared login theme

- POS + KDS login use the same green split-panel shell as Admin/Superadmin (`AdminLoginLayout` + `styles/login-shell.css`).
- Product copy differs (POS floor / KDS board); fonts match admin (Fraunces + IBM Plex).

## 2026-09-28 — Serve catalog media when DEBUG=False

- Broken `https://api.meelmate.in/media/catalog/...` was 404: file existed under `MEDIA_ROOT`, but `static()` only mounts `/media/` when `DEBUG=True` (and is a no-op otherwise).
- Fix: always register `django.views.static.serve` for `^media/` in `config/urls.py` until object storage or Caddy `file_server` takes over.

## 2026-09-28 — Admin empty states + Add CTAs

- Shared `AdminEmptyState`: illustration blob + title + copy + optional **Add …** button that focuses the side form.
- Wired across menu, tables, staff, branches, suppliers, inventory, receive, transfer, POs, tax, reservations, waste, printer, shifts, reports.
- Primary create buttons use **Add** wording (not bare + / Create).

## 2026-09-28 — Add forms open on demand

- List/empty is the default; add/edit forms stay hidden until **Add** (or Edit).
- Cancel / successful save closes the form again.

## 2026-09-28 — Add/edit as offcanvas drawer

- `AdminDrawer`: right slide-over overlay (backdrop + Escape) so lists keep full width.
- Admin CRUD forms (tables, staff, menu, inventory, receive, etc.) open in the drawer, not a side column.

## 2026-09-28 — Document click → detail drawer

- Purchase orders, receives, and transfers: click a card to open a wide detail drawer (meta + full lines).
- Detail fetches `GET …/<id>/` when available; list snapshot used as fallback.
- PO detail keeps Mark ordered / Cancel actions; selected card uses `is-selected`.

## 2026-09-28 — 12-hour time display

- Shared `lib/datetime.ts` (`formatDateTime` / `formatTime`) always uses `hour12: true`.
- Wired across admin, POS, and superadmin surfaces that previously used bare `toLocaleString()`.

## 2026-09-28 — POS seat chips match table capacity

- Seat pick was hardcoded A–D; now uses `Order.table_capacity` from the linked table (2 seats → A, B).
- Takeaway (no table): only **No seat**. Already-used seats still appear if capacity was reduced.

## 2026-09-28 — POS line quantity +/-

- Add sheet already sets qty when adding; ticket lines now have **− / +** via `POST /orders/lines/<id>/quantity/`.
- Unbilled only; stock re-checked excluding the current line reservation.

## 2026-10-03 — Cafe subdomain `/` → admin login

- `{slug}.meelmate.in/` redirects to `/admin/login` (`web/src/middleware.ts` + HubLanding fallback).
- Apex `meelmate.in/` stays the enquiry hub. Missing shops still show enquiry via login `useHostShopGate`.
- `tenantBaseDomain` accepts hostname so middleware can resolve slug without `window`.

## 2026-10-04 — POS mobile Phase 6 split bill

- [CODE_FACT] `meelmate-app` TicketScreen: select unbilled lines → Bill selected (`line_ids`); Bill seat chips; Bill all; Discard unpaid bill.
- After pay/close with remaining unbilled lines, stay on ticket and bill the next slice (same API as web `split-bill.md`).
- Docs: `meelmate-app/docs/PHASE6.md`, `docs/v2/types/pos-mobile.md` Phase 6.

## 2026-10-13 — Production-readiness audit + master brain

- [DECISION] Added `docs/v2/brain/BRAIN.md` (master overview, scorecard, phased gap list) + `RESEARCH.md` (competitors, GST/FSSAI/CCPA/DPDP) + `audits/` (frontend, backend).
- [CODE_FACT] Blocker: API views are `AllowAny`; tenant comes from host/`X-Tenant-Slug` and is never matched to `request.user.tenant` → cross-tenant + unauthenticated GET exposure (e.g. `billing/views.py:57-70`). Phase 0 in BRAIN.md.
- [CODE_FACT] Receipt lacks GSTIN/FSSAI/SAC/address; client fabricates 5%/2.5% GST fallback (`web/src/app/pos/receipt/[invoiceId]/page.tsx:89-117`).
- Specialist agents in `.claude/agents/` (meelmate-frontend / -backend / -research); root `CLAUDE.md` points to brain.

## 2026-10-13 — FE Phase 0: security headers, session/outbox safety, auth error handling

- [CODE_FACT] `web/next.config.ts` `headers()` sends CSP (derived at build time from `NEXT_PUBLIC_API_BASE` origin + `https://*.{NEXT_PUBLIC_TENANT_BASE_DOMAIN|meelmate.in}`; `script-src 'self' 'unsafe-inline'` (+`'unsafe-eval'` in dev only), `frame-ancestors 'none'`), X-Frame-Options DENY, nosniff, Referrer-Policy, Permissions-Policy (camera/mic/geo off), HSTS (prod only, no preload). Verified on `next start`: no CSP violations on `/`, all login pages, receipt.
- [CODE_FACT] `web/src/lib/apiCore.ts` is shared by all API clients: `API_BASE` (127.0.0.1 fallback only when `NODE_ENV=development`; prod default same-origin `/api/v1`), `ApiError.requestId`, friendly messages (network / 401 session expired / 403 permission / 429 throttled), `(Ref: <request_id>)` appended to error text. 401 (or 403 "invalid token") with a token sent → clear that surface's session + redirect to its login, which shows "Session expired, please sign in again." via sessionStorage notice.
- [CODE_FACT] Stored session JSON is parsed with try/catch (`parseStoredJson`); corrupt data clears the session.
- [CODE_FACT] POS outbox rows carry `user_id`, `tenant_slug`, `branch_id`. Only the signed-in owner's jobs are listed/flushed (replayed with their slug/token/branch); others are kept and counted in the banner. Token-expiry 401 mid-flush puts the job back to `pending`. In-tab flush lock + stale `syncing` (>2 min) recovery added. Rows queued before this change (no owner) are never auto-flushed.
- [DECISION] Logout does NOT clear the outbox (would lose payments); floor Sign out shows an in-app warning when the user has unsynced jobs. Dismissing a queued job needs an in-app confirm, with strong wording for bill/pay/close.
- [DECISION] Admin surface is owner/manager only (login rejects other roles; AdminShell shows a no-access panel for stale sessions). Kitchen accounts are rejected on POS/Admin login ("KDS only").

## 2026-10-13 — BE Phase 0: tenant auth, role matrix, throttles, token TTL, prod settings/compose

- [CODE_FACT] `apps/core/permissions.py`: `IsTenantMember` is now the REST_FRAMEWORK default permission (tenant resolved → `400 tenant_required`; active real `User` → else 401; print agent → `403 staff_required`; `user.tenant_id != request.tenant.id` → `403 tenant_mismatch`). `tenant_permission(read=Cap.X, write=Cap.Y)` adds the role check; `PUBLIC_ENDPOINTS` = health, auth-login, ops-login, public-shop-resolve, public-enquiry-create. All `AllowAny` decorators outside that list were replaced.
- [CODE_FACT] `apps/core/roles.py` holds the only role → capability table (`ROLE_MATRIX`); documented in `docs/v2/types/pos-permissions.md`. `billing_permissions.user_can_create_bills` now uses it (kitchen/staff/print agent/other shop never bill; waiter flag unchanged) and is also applied to `billing/invoices/<id>/lines/`.
- [CODE_FACT] Permission exception classes live in `apps/core/api_errors.py`, not `exceptions.py`: the default permission class is imported while DRF builds `APIView`, and importing `rest_framework.views` from it causes a circular import. Envelope `error.code` now uses DRF's exception code (`not_authenticated`, `permission_denied`, `throttled`, …) instead of the generic `detail`.
- [CODE_FACT] `PrintAgentTokenAuthentication` removed from default authenticators; only print-jobs list/ack/heartbeat opt in (`IsTenantMemberOrPrintAgent`). Added `authenticate_header` so a missing credential is 401, not 403.
- [CODE_FACT] `apps/core/authentication.py`: `ExpiringTokenAuthentication` (`AUTH_TOKEN_TTL_DAYS`, default 30; expired → 401 + token deleted) and `issue_token()` used by login, ops login and ops shop preview so an expired key is rotated.
- [CODE_FACT] `apps/core/throttling.py`: per-IP throttles with rates read per request from `MEELMATE_THROTTLE_RATES` (login/ops_login 10/min, enquiry 5/min). `config/test_runner.py` clears caches before each test so counters don't leak; throttling stays on in tests. Prod uses a Redis cache + `NUM_PROXIES=1` (Caddy).
- [CODE_FACT] CORS: no allow-all, even with DEBUG. `CORS_ALLOWED_ORIGINS` (localhost/127.0.0.1 :3000/:3001) + `CORS_EXTRA_ORIGINS` + regex `https://([a-z0-9-]+\.)?{TENANT_BASE_DOMAIN}`; `x-request-id` exposed.
- [WORKAROUND] Local "no CORS headers" was a different project's `manage.py runserver 8000` (dev-mate, PID 74407) bound to `127.0.0.1:8000`, which shadows Docker's `*:8000`. `localhost:8000` reached Docker. The dev DB also had 4 unapplied migrations (`core.0013/0014`, `printjobs.0002/0003`), so every request touching `Tenant` returned 500. Migrations were applied.
- [CODE_FACT] `config/settings.py`: `PRODUCTION` flag (local_settings or `DJANGO_PRODUCTION=1`) → HSTS (1y, subdomains, preload), SSL redirect (except `/health/`), secure cookies, `SECURE_PROXY_SSL_HEADER`, X-Frame DENY, nosniff. It refuses a placeholder/short `SECRET_KEY` or the `meelmate` DB password. Env overrides: `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`. `check --deploy` is clean with the server example + real env secrets.
- [DECISION] `docker-compose.prod.yml`: baked image (`backend/.dockerignore`, `SKIP_PIP_INSTALL=1`), one-shot `migrate` service gating api, gunicorn (2*CPU+1) with a timeout, db/redis not published, Redis requirepass, secrets from `.env.prod`, api/web bound to 127.0.0.1. Deploy scripts are not switched yet; `backend_restart.sh` no longer has `migrate || true`.
- [CODE_FACT] Fixed while getting the suite green: `create_staff_user` rejected username-only staff ("email and password required"); ops `days_left`/`trial_days` used `timedelta.days`, so a new 14-day trial showed 13 (now rounded up). Stale tests that clashed with the Kerala demo seed (T1–T8 tables, demo staff, `chicken` stock, removed `masala-peanuts`) were adapted.
- [CODE_FACT] `apps/core/tests/test_tenant_isolation.py` (27 tests) walks every `/api/v1/` URL and checks: anonymous denied, token A + slug B → 403 with no data, print agent denied outside its 3 endpoints, ops rejects shop users, exact public allowlist. It also covers role cases, throttles, token expiry and CORS.

## 2026-10-14 — Phase 1: legal bill, money integrity, controls, day close (5 parallel agents)

- [DECISION] GST per line on taxable value after proportional discount/service-charge allocation; invoice totals = line sums; round-off to rupee stored separately (`billing/tax_engine.py`, `legal.py`). Composition → Bill of Supply, no tax. Supplier details frozen in `supplier_snapshot` at close.
- [DECISION] Fiscal number assigned at **close** (`fiscal.DocumentSequence`, select_for_update); open bills show `OPEN-…` / "PRE-BILL (NOT A TAX INVOICE)". Series: `2627-0001`, `BS2627-…`, `CN2627-…`, per-branch prefix when branch has its own GSTIN.
- [DECISION] Manager PIN (`apps/core/approvals.py`): single-use 120 s token, action-bound, header `X-Manager-Approval`; managers self-approve. Required for void/cancel after kitchen send, discount increase, refund, reprint, discard, cash variance > ₹100. Service-charge removal is free (CCPA).
- [DECISION] Day close (`apps/cashdesk`): one till session per branch, blind count, Z reports numbered + immutable, business-date cutoff 05:00.
- [DECISION] Handoff codes bound to the requesting browser (`mm_handoff_bind` cookie) — single-use code alone still allows login CSRF.
- [CODE_FACT] New mutations must use `billing.locking` (`lock_invoice`, `assert_open`, `conflict_response`). Closed/void invoices → 409.
- [CODE_FACT] Payments idempotent via `idempotency_key` (body or `Idempotency-Key`); outbox always sends one and re-reads rows from Dexie before replay (fixed stale provisional-id bug).
- [CODE_FACT] Quality gates: `npm run lint|typecheck|test|e2e`, `scripts/ci/backend_checks.sh`, `docs/v2/TESTING.md`; GitLab `lint`/`test` stages gate MR + deploy. Tests use MD5 hasher (suite 826 s → 95 s). Concurrent runs: `DJANGO_TEST_DB_NAME`.
- [CODE_FACT] QR encoder is in-house `web/src/lib/qr.ts` (no dependency).
- [WORKAROUND] Web container is a production image — UI changes need `docker compose up -d --build web`.
- Open: print-agent ESC/POS layout still old; KDS hides tickets once bill closes; discard-needs-PIN friction.

## 2026-10-14 — Review fixes round (agents F, G, H)

- [DECISION] Place of supply for restaurant service = the outlet (IGST Act §12(4)); buyer GSTIN never switches to IGST; only an explicit `place_of_supply_state` override does.
- [DECISION] Approval tokens are bound to object (+ amount/unit for refund & discount); mismatched token is not consumed; refund approval checked after the credit-note total is computed, inside the transaction.
- [DECISION] Discount approval covers the configured value (fixed or percent); percent approval approves the percentage.
- [DECISION] Lowering qty on a fired line = void → `void_line` PIN + reason (online-only path).
- [DECISION] `GET …/receipt/` is read-only; `POST …/receipt/print/` claims the original once; later prints go via `/reprint/` (DUPLICATE). A `printed` agent BILL job counts as original issued.
- [DECISION] Discard needs no PIN (audited); KDS shows lines until served even after the bill closes.
- [CODE_FACT] Numbers stay ≤ 16 chars: widen counter past 9999, shorten prefix (drop dash, then trim series). Branch series chosen under a tenant-row lock. Legacy pre-numbered bills renumbered at close unless kind/series/FY already match (`invoice.renumbered` audit).
- [CODE_FACT] `create_invoice_from_order` locks the order row (concurrent bill calls → one invoice).
- [CODE_FACT] Print agent 0.3.0: layout built once → ESC/POS or text preview (`--preview`); 58mm=32 cols, 80mm=48; native `GS ( k` QR; job kinds `credit_note`, `z_report`; KOT payload `kot_type new|addon|cancel`.
- [WORKAROUND] Handoff redeem keeps one in-flight promise and replaces any stored session (StrictMode double effect showed the old user).

## 2026-10-17 — FE: tenant-timezone dates + currency formatting (closes Phase 1)

- [CODE_FACT] Bug confirmed live at 01:35 IST: `new Date().toISOString().slice(0, 10)` gave `2026-10-16`, so admin Shifts ("today's shifts") and the POS floor (today's reservations) queried yesterday between 00:00 and 05:30 IST. The backend reads `from`/`to` as shop-local dates (`shift_services.list_shifts`, `tables.selectors.list_reservations`).
- [CODE_FACT] `web/src/lib/tenantLocale.ts` caches `{slug, timezone, currency_code}` from `/tenant/me/` (POS/admin/KDS login, POS floor, KDS board, `useTenantFeatures` on every admin page). It falls back to the device timezone and INR. The last shop loaded wins if one browser serves two shops.
- [CODE_FACT] `lib/datetime.ts`: `todayYmd(tz?, now?)` (en-CA `Intl` → `YYYY-MM-DD`), `addDaysYmd` (pure UTC calendar math; replaced `reports/shiftIsoDate` and ShopDashboard's local-noon `setDate` trick). `formatDateTime`/`formatTime` now default to the shop's timezone.
- [CODE_FACT] `formatCurrency` moved from `lib/receipt.ts` to `lib/money.ts` (+ `currencySymbol` for field labels). `dayReport.formatMoney` no longer hardcodes `₹` (it also gains digit grouping, e.g. `₹1,23,456.50`). Admin menu/receive/purchase-orders/waste use it. No `₹` literals remain in `web/src` outside comments.
- [WORKAROUND] Local verification: port 8000 on 127.0.0.1 was held by another project's runserver (`~/Projects/ila-foundation`), so the API was also published on 8001 through a scratch compose override and `.claude/launch.json` `web-dev` runs `next dev` with `NEXT_PUBLIC_API_BASE=http://localhost:8001/api/v1`.
- Open: reservation `datetime-local` inputs still read and write in the device timezone (fine while devices are set to the shop's timezone).

## 2026-10-17 — Phase 2: reliability, ops, POS ergonomics, printing (6 parallel agents)

Offline sync
- [DECISION] Replay safety = `Idempotency-Key` header (= outbox `client_uuid`). `apps.sync.idempotency.idempotent` stores `IdempotencyRecord` in the same transaction as the mutation; only 2xx stored; replay returns the stored body with `meta.replayed` + `Idempotent-Replayed: true`; same key with another body/user → 409 `idempotency_conflict`. Payments keep their own `idempotency_key` (lenient replay contract).
- [CODE_FACT] The decorator must sit below `@api_view` (else `request.user` isn't token-authenticated and permissions haven't run). Concurrent same-key requests serialise on the unique index (savepoint insert, `IntegrityError` → `SELECT … FOR UPDATE`).
- [CODE_FACT] Every custom request header must be in `CORS_ALLOW_HEADERS` (`idempotency-key`, `x-offline-replay`), or the browser preflight fails and the POS treats the call as offline.
- [DECISION] Outbox failure classes: 401 → pending + stop; network/408/425/429/5xx/non-JSON → backoff 10 s ×2 up to 5 min; other 4xx → `error` with reason + next step. A stuck job holds only jobs sharing an order/invoice/provisional id/table; `mutateOrQueue` on `/orders/lines/<id>/…` must pass `scope: <order id>`. `tenant_suspended`/`subscription_expired` show the account message and "Don't dismiss".
- [DECISION] `/sync/transactions/` stays a store-only ledger for the RN app; the web outbox no longer posts to it. Retention via `purge_old_idempotency_records(days)` (daily beat).

Backend platform
- [DECISION] Per-device `core.AuthToken` (sha256 digest, label, throttled `last_used_at`, `expires_at`, 20/user). `core.0017` copies DRF keys so signed-in devices survive the deploy (verified: an existing browser admin session kept working). Password change / deactivation revokes all tokens via a `User.save` hook.
- [DECISION] Tenant lifecycle in the default permission: 403 `tenant_suspended` (only logout + `auth/me`), 403 `subscription_expired` read-only with an allowlist (logout, password, day close, print/reprint, drawer, clock-out). Contract `tenant-lifecycle.md`.
- [WORKAROUND] The local `democafe` trial had lapsed (2026-09-20), so the new rule made it read-only and broke the demo/e2e flow. `bootstrap_pos_demo` now extends a lapsed demo trial by `DEFAULT_TRIAL_DAYS`.
- [DECISION] Pagination opt-in `?limit=&offset=` (≤ 200) → `meta.pagination`; `data` stays an array; unbounded histories capped; `/orders/?active=1` never capped.
- [CODE_FACT] Hot indexes via `AddIndexConcurrently` (`atomic=False`), incl. expression index `COALESCE(closed_at, created_at)` for bill history. `kds_queue` rewritten (3.5 s → ~90 ms at 600k orders).
- [CODE_FACT] Beat schedule in `config/celery.py`; catalog images verified by Pillow (JPEG/PNG/WebP only; GIF/SVG rejected).

POS / KDS
- [DECISION] KDS bumps forward-only; owner/manager may recall one step from ready/served (never to `pending`), audited `order.line.recall`; status read under `select_for_update`.
- [DECISION] POS shortcuts: `/` search, F2 KOT, F4 bill, F8 pay/close, F9 takeaway, `?`/F1 help (`POS_SHORTCUT_HELP`). No `window.confirm`/`prompt` left (`useConfirmDialog`). jsx-a11y recommended rules are errors.
- [DECISION] Offline, reducing/voiding a fired line is blocked (PIN can't be replayed), not queued.
- [CODE_FACT] `usePolling`: first load always runs (even in a hidden tab — found in browser testing: the floor stuck on "Loading floor…" when opened in a background pane); repeats pause (floor) or slow (KDS 15 s) while hidden.
- [WORKAROUND] Vitest needs `oxc.jsx.runtime = "automatic"` (tsconfig `jsx: preserve`); component tests use `tests/unit/renderHelpers.ts`.

Printing
- [DECISION] KOT routing by station **code** on Category/MenuItem, resolved per branch (item → category → default kitchen → unrouted). Agents without stations (incl. pre-0.4.0) get unrouted jobs and jobs no live station agent serves.
- [DECISION] Poll claims jobs (`FOR UPDATE SKIP LOCKED`); exactly one receipt original per bill (pending/failed-untaken agent jobs are rewritten to DUPLICATE when the web claims the original).
- [DECISION] `drawer_kick` only to agents listing it in `kinds=` (0.4.0+); auto on live cash payments when `cash_drawer_enabled`; skipped on idempotent replays and `X-Offline-Replay: 1`; manual no-sale needs `Approval.OPEN_DRAWER` + AuditLog `cash_drawer.open`. Button on `/pos/day`.

Frontend platform
- [DECISION] PWA via hand-written `public/sw.js?v=<BUILD_ID>` (no Workbox), pos/kds layouts, production only; never caches API, Authorization, cross-origin, `/media`, RSC. Unvisited dynamic POS URLs get `/offline.html`. Kill switch `NEXT_PUBLIC_DISABLE_SW=1`. One root manifest (Next overrides nested ones) → KDS via manifest shortcut.
- [DECISION] Frontend Sentry = ~3 KB lazy envelope sender (no `@sentry/*`), scrubbed, off unless `NEXT_PUBLIC_SENTRY_DSN`.
- [CODE_FACT] Session hooks follow other tabs via `lib/sessionSync.ts` (150 ms batching). Next 15.5.28; remaining audit items are postcss-in-Next (needs Next 16) and lint-only tooling.

Ops
- [CODE_FACT] `/health/` is liveness only (no DB) and answers GET + HEAD (DRF `api_view(["GET"])` gave 405 to `curl -I`). `/health/ready/` (`apps/core/health.py`) checks DB, Redis, migrations; 503 `not_ready`; reports `release`; public.
- [CODE_FACT] `envelope_exception_handler` used to turn unhandled DRF exceptions into 500s without logging them (nothing reached logs or Sentry); it now logs `unhandled_api_exception`.
- [DECISION] Backend Sentry (`config/sentry.py`) off unless `SENTRY_DSN`; no PII, no request bodies, no locals; scrubs pin/password/token/approval/code; tags request_id, tenant, branch.
- [DECISION] Backups + weekly restore drill in the prod `backup` service (`scripts/ops/`). Restoring over the live DB never drops it (restore aside, swap names). Verified on the dev Postgres into scratch DBs.
- [WORKAROUND] `docker compose up -d` replaces running dependents before a `service_completed_successfully` one-shot runs, so a failing gated `migrate` means downtime → `deploy_staging.sh` runs `compose run --rm migrate` before `up`. Rollback: `DEPLOY_REF=<sha>` or re-run an old GitLab deploy job (migrations are not reversed).
- [WORKAROUND] Caddy: several `?Header` defaults in one `header {}` block apply only when all are missing → one directive per header.
- [WORKAROUND] Tests that provision a tenant copied the ~8 MB demo menu images into `backend/media/catalog/<tenant_id>/` on every run: 8,098 orphan folders / 67 GB on the dev machine, disk at 99%, and Docker Desktop stopped. `MeelmateTestRunner` now uses a temporary `MEDIA_ROOT` and deletes it.

Verification (lead): backend 425 tests OK; web typecheck/lint (0 warnings)/223 unit tests/production build; browser on the production build: legacy admin token upgraded, read-only mode message on a lapsed trial, SW update toast, floor → item (keyboard) → F2 KOT → F4 bill (CGST/SGST 2.5%) → F8 cash → tax invoice 2627-0046 in IST, idempotency records stored for every step, KDS chime controls + forward-only, printer stations CRUD + in-app confirm, phone layout without horizontal scroll.

## 2026-10-17 — Phase 3 #1 slice 1: menu modifiers / add-ons (BE + FE agents in parallel)

Pilot client answers (same day): Windows counter, no Swiggy/Zomato (Phase 3 #4 dropped for the pilot), kitchen reads Malayalam + English, no bar, very low turnover, regular GST 5%. Contract: `types/modifiers.md`.

- [DECISION] Reusable `ModifierGroup` (min/max select) → `ModifierOption` (price ≥ 0) linked to items via `MenuItemModifierGroup` (link order = POS order). Soft delete; re-adding a name reactivates. Writes owner/manager only, audited `catalog.modifier.*`.
- [DECISION] `OrderLine.modifiers` / `InvoiceLine.modifiers` / `CreditNoteLine.modifiers` are JSON snapshots `{option_id, group_id, group_name, name, price}`; line `unit_price` = variant/base + Σ option price; `name_snapshot` never includes modifiers. Modifiers share the item's GST rate + SAC (no separate tax line).
- [DECISION] Order billing now uses `OrderLine.unit_price` (the snapshot, as `orders.md` always said); `add_invoice_line` reads the catalog only for direct invoice lines. Before this, bills silently re-read the current menu price.
- [DECISION] Item payload carries `modifier_groups` (POS: active groups with ≥1 active option) and `modifier_group_ids` (every link, so the admin PUT round-trip doesn't drop links to removed/empty groups).
- [DECISION] `/orders/kds/` uses `KdsOrderSerializer` (`modifiers: string[]`); `/orders/` lines carry full snapshot objects. KOT `lines[].modifiers` (≤12 × 40 chars) incl. CANCEL KOTs; agent 0.5.0 prints `  + Name`; older agents ignore it → admin Printer page warns when modifiers exist and an agent reports < 0.5.0.
- [DECISION] No offline-replay leniency: an option deactivated while offline fails the replay with the group-named message.
- [CODE_FACT] New NOT NULL JSON columns use `db_default=[]` (Postgres `ADD COLUMN … DEFAULT '[]'::jsonb NOT NULL`, instant) so pre-deploy code keeps inserting while `migrate` runs.
- [CODE_FACT] Name uniqueness `UniqueConstraint(F("tenant"), Lower("name"))` / `(F("group"), Lower("name"))`; services check `name__iexact` and map an `IntegrityError` race to 400.
- [CODE_FACT] Web: `lib/lineModifiers.ts` normalises line modifiers on every surface (missing / `string[]` / objects); `lib/money.ts` gained decimal-safe `addMoney` / `multiplyMoney` (integer 1/10 000 units) — use them instead of `Number()` sums.
- [CODE_FACT] POS picker = native radio (max 1, plus "None" when optional) / checkbox chips in `<fieldset>`; Add disabled with the same wording as the API ("Choose Spice level"). Multi-size items apply the chosen modifiers to every size in that sheet.
- [WORKAROUND] From the host use `localhost:8000` for the dev API; `127.0.0.1:8000` is another project's runserver. `.claude/launch.json` has `web-dev-local` pointing there.
- [WORKAROUND] E2E smoke skips menu tiles marked "options" (demo dosa / chicken roast / beef fry have a required group).

Verification (lead): backend 453 tests OK (`backend_checks.sh` all gates), print agent 48 OK, web lint 0 / typecheck / 255 unit tests. Browser (dev, democafe, e2e users): Dosa sheet blocks Add with "Choose Spice level" → Masala + Medium spice + Extra cheese + Egg ×2 = ₹125 each / ₹250 → ticket shows `+` rows → KOT payload + 0.5.0 58 mm render show the modifiers → KDS card shows them → bill CGST/SGST 2.5% + round-off = ₹263 → tax invoice 2627-0047 lists modifiers (priced ones with amount). Admin Modifiers tab renders both demo groups.

## 2026-10-17 — Phase 3 #1 slice 2: table shift / merge / move lines (BE + FE agents in parallel)

Contract: `types/table-moves.md`.

- [DECISION] Three endpoints (`Cap.ORDERS_WRITE`, `@idempotent`, audited, no PIN): `move-table` (shift; target must be free), `merge` (sources → status `merged` + `merged_into`, their tables become `OrderTable` links that stay occupied, label "T8+T9"), `move-lines` (to an order or a free table, which opens a new order; emptying the source merges it and frees its tables).
- [DECISION] `Order.CLOSED_STATUSES` (billed, cancelled, merged) / `ACTIVE_STATUSES` are the only status lists; web mirrors them in `lib/orderStatus.ts`. Merged orders don't count as cancellations in day close.
- [DECISION] Lines on any invoice never move; orders with a closed bill can't be shifted/merged (receipts read `table_label`/`number` live — a closed invoice must reprint identically).
- [DECISION] Fired lines that change table print `kot_move` ("TABLE MOVE T7 -> T8 … do not cook again") as a separate job kind claimable only via explicit `kinds=` (agent 0.5.0). Agents before 0.5.0 render unknown `kot_type` as a NEW KOT, so a move must never be a `kot` job. Merge prints nothing (joined tables keep their food).
- [DECISION] POS moves are online-only and blocked while the ticket has unsynced outbox jobs; one `Idempotency-Key` per picked target.
- [CODE_FACT] Lock order is orders → tables → lines everywhere: `orders.table_moves` locks orders in id order; `services._lock_line_with_order` makes KDS bump / void / qty change lock the line's current order first, then the line, and follow a line a merge just moved (views now use the returned line). Fixed a bump-vs-merge deadlock found in review.
- [CODE_FACT] A table is busy when it is the primary or a linked table of an active order (`tables.services.active_orders_on_tables`); closing an order calls `release_order_tables_if_idle`. Floor snapshot is now a fixed 3 queries (was one per table).
- [CODE_FACT] Lines move with `QuerySet.update(order=…)` (no `updated_at` bump), so moved void lines don't reappear in the day's void report. Line ids survive moves, so the KDS doesn't chime for merged/moved lines.
- [WORKAROUND] A production service worker left on `localhost:3000` (from a `web-prod` run) keeps serving old JS to `npm run dev` — the new "Move / merge" button was missing until the SW was unregistered and caches cleared (DevTools → Application, or `navigator.serviceWorker.getRegistrations()`).

Verification (lead): backend 489 tests OK (`backend_checks.sh` all gates), print agent 54 OK, web lint 0 / typecheck / 288 unit tests. Browser (dev, democafe, e2e cashier): ORD-0080 on T7 (2 lines fired) → Move table T8 (confirm copy, T7 free, T8 occupied, `kot_move` T7→T8 rendered by agent 0.5.0, audit row) → ORD-0081 on T9 merged in (label "T8+T9", floor "Joined · ORD-0080 / with T9", old ticket shows "Merged into ORD-0080") → 1 fired line moved to free table 10 (new ORD-0082, `kot_move` "T8+T9 → 10, now on ORD-0082") → both billed: T8, T9, 10 all free. Sheet at 375 px: no horizontal scroll, 48 px targets.

## 2026-10-17 — Module switches 1–3: kitchen screen ≠ KOT, counter preset, Stock off ignores recipes

Contract: `types/plan-modules.md`. Trigger: the pilot is menu + billing + takeaway + KOT printer, and the switches only hid screens.

- [DECISION] `orders.kds` is the kitchen *screen* only (label "Kitchen screen (KDS)", was "Simple KOT"). KOT tickets and their print jobs belong to `billing.pos` (they never checked `orders.kds`). `tables.floor` now depends on `billing.pos` (was `orders.kds`), so a dine-in shop can run tables + a KOT printer without a KDS. Keys unchanged: no data migration, existing shops keep their sets.
- [DECISION] New `counter` preset = `billing.pos` + `hardware.print`. `small` (billing + KDS) stays the default, so existing shops still infer `small`. `hardware.print` relabelled "Printers (KOT & bill)".
- [DECISION] `orders.kds` is no longer `required_in_small`; only `billing.pos` is locked on in the new-shop form (field name kept; panel shows "always on" only where locked).
- [DECISION] Stock off ⇒ `assert_menu_qty_available`, `deduct_for_menu_sale` and `restock_for_menu_return` are no-ops (`inventory.services.stock_tracking_on`). No back-fill when Stock comes back on; recount first. Before this, demo-seeded recipes (seeded regardless of plan) silently blocked sales in shops without the Stock module, with the Stock pages hidden.
- [CODE_FACT] Stock-behaviour fixtures (inventory `InventoryTests`, `BillingTests`, fiscal `FiscalFixture`) now provision with `inventory.stock` on, matching their old behaviour. `provision_trial_tenant` accepts any `VALID_PRESETS` value (was a hardcoded small/big tuple).
- [CODE_FACT] Still UI-only on the server: tables, KDS, printers, stock endpoints; `hardware.print` off does not stop print jobs being queued. Tracked as follow-ups in BRAIN §5 ("Module switches do real work").
- [WORKAROUND] To check superadmin without the ops password, mint a temporary `AuthToken` via `manage.py shell` (`issue_token(user, device_label=…)`) and set `meelmate.ops.token` / `meelmate.ops.user` in localStorage; delete the token after. Don't run `bootstrap_ops_admin` for this: it resets the ops password.

Verification (lead): backend 506 tests OK (full `manage.py test`, own test DB `test_modfix`; includes the parallel line-discount session's work in progress), web lint 0 / typecheck / 342 unit tests (new `tests/unit/planModules.test.ts`). Browser (dev, superadmin → New shop): "Counter shop" selects Billing (locked) + Printers only; turning Tables on keeps the kitchen screen off and the preset reads "Custom". Dev API `/ops/modules/` serves the new labels, dependencies and `counter` preset.

## 2026-10-17 — Phase 3 #1 slice 3: complimentary (NC) + item discounts (BE + FE agents in parallel)

Contract: `types/line-discounts.md`.

- [DECISION] Item adjustment (`percent` / `fixed` ₹ off the whole line, capped / `nc`) lives on `OrderLine` and travels with it (moves, split, discard + re-bill); copied to `InvoiceLine` (new nullable `InvoiceLine.order_line` link) and mirrored while the bill is open. Whole-bill NC (`POST /billing/invoices/<id>/no-charge/`) needs no payments, clears bill discount + service charge, closes at ₹0 with no payment and takes the next normal-series number.
- [DECISION] Approval: `Approval.NO_CHARGE` for nc, `Approval.DISCOUNT` (amount + unit) for percent/fixed, bound to the order line (whole bill: the invoice). Turning on / switching kind / raising needs a PIN; removing / lowering / reason-only is free — same rule as the bill discount.
- [DECISION] GST: item adjustments are pre-supply discounts on the invoice (s.15(3)(a)) — NC lines have taxable value 0. Bill discount is applied on Σ line nets (fixed capped at nets). Stock is still deducted for NC/discounted lines.
- [DECISION] Lock order for adjustments on an open bill is invoice → order → order line → invoice line (same as close/discard, which lock the invoice first). Table moves (orders → tables → lines) never lock invoices, so the two can't deadlock.
- [DECISION] Credit notes: NC lines are not creditable or restocked (remaining 0); `line_basis` treats any adjusted line as stored values. Day close: `item_discount`, `no_charge`, `no_charge_lines`; `discounted_bills` counts bill or percent/fixed item discounts (NC alone shows under complimentary).
- [CODE_FACT] `compute_bill(LineInput(subtotal, rate, discount=0))`: with no adjustments the output is identical to the old engine (600-case fuzz test against a frozen copy). `Invoice.subtotal` stays gross; `line_discount_amount` / `no_charge_amount` are recomputed in `apply_tax`.
- [CODE_FACT] Lines added directly via `POST /billing/invoices/<id>/lines/` have no order line, so they can't get an item discount (whole-bill NC still covers them). Bills opened before this deploy link the line on first adjustment only when exactly one invoice line matches; otherwise "discard and re-bill".
- [CODE_FACT] Web: `lib/pos/lineDiscounts.ts` (preview in paise, approval rule, labels), `LineDiscountSheet` (NC / % / ₹, preset `NC_REASONS`), `BillNoChargeButton`; online only, one `Idempotency-Key` reused for the PIN retry (backend `@idempotent` stores only 2xx). Agent 0.5.0 prints the adjustment rows, "Item discounts" / "Complimentary" totals and a `COMPLIMENTARY - NO CHARGE` banner; older agents print correct totals but no adjustment rows.
- [WORKAROUND] When the Browser pane is hidden, clicks fail ("pane is not displayed"); the lead verified by calling the same endpoints from the logged-in page (`fetch` with the POS token) and reading the rendered ticket/receipt pages.
- Open question for research: staff meals / free supplies to related persons may fall under GST Schedule I (gifts to employees ≤ ₹50,000/yr are not a supply); no code change.

Verification (lead): backend 527 tests OK (all gates, with another session's uncommitted plan-module work in the tree), print agent 59 OK, web lint 0 / typecheck / 342 unit tests. Live API as e2e cashier with a temporary manager PIN (cleared afterwards): 10 % without approval → 403; token for line B refused on line A; with PIN → 200; NC with PIN → 200; lowering to 5 % free; raising back → 403. Ticket page: "Complimentary · Kitchen error", "−5 % · Regular customer", was/now prices, Items ₹150 / item discounts −₹5 / complimentary −₹50 / subtotal ₹95. Bill: NC line taxable 0; discounted line taxable 95, CGST+SGST 2.38 each, round-off +0.24, total ₹100 → closed 2627-0050, receipt rows correct. Whole-bill NC: 403 without PIN, ₹0 with it, closed with no payment as 2627-0051, receipt banner "COMPLIMENTARY — NO CHARGE". Day summary: item_discount 5, no_charge 150, no_charge_lines 2, discounted_bills 1.

## 2026-10-17 — Phase 3 #1 slice 4: preset kitchen notes (BE + FE agents in parallel)

Contract: `types/kitchen-notes.md`.

- [DECISION] Presets `catalog.KitchenNote` (+ tenant-scoped `KitchenNoteCategory` link; empty = all items), ≤ 30 chars, ≤ 40 active per shop (cap serialised with `select_for_update(no_key=True)` on the tenant row — a plain `FOR UPDATE` would block every insert for that shop during FK checks). Owner/manager writes, audited `catalog.kitchen_note.*`; reads for every role. No plan gating: KOTs belong to `billing.pos`.
- [DECISION] Line note limit 40 → 80. Server normalises (trim, collapse whitespace incl. newlines/nbsp) and **cuts** at 80 instead of refusing (offline replays); raw input over 255 → 400. The POS refuses > 80 itself (Add/Save disabled with the reason) so nothing typed disappears silently. POS format: `preset1, preset2 · free text`.
- [DECISION] `POST /orders/lines/<id>/note/` edits pending lines only (fired → "Already sent to the kitchen — tell the kitchen or void and re-add."); `@idempotent`, `_lock_line_with_order`, not audited; queued offline as `order.line_note` with the order as scope.
- [DECISION] KOT / ADD-ON / CANCEL and now `kot_move` slips carry the note (≤ 80); agent 0.5.0 prints it wrapped at the item size, `·` → `-` (ASCII printer). KDS shows it as a sky-blue italic box, distinct from the yellow modifier list.
- [CODE_FACT] POS `MenuItem.category` (id, already in `/catalog/items/`) scopes presets; presets are fetched with the menu on the ticket page and cached offline with it (`lib/pos/offline/cache.ts`). `parseKitchenNote` matches presets longest first, only before `, ` / ` · ` / end.

Verification (lead, browser pane hidden → live API from the logged-in POS page + rendered pages): backend 554 tests OK (all gates), print agent 65 OK, web lint 0 / typecheck / 370 unit tests. 7 demo presets with correct scope; cashier create → 403. Add sheet: Tender coconut (Beverages) offers No ice / Less sugar, Dosa doesn't; counter 0/80. ORD-0085: note `  No ice,   Less sugar  · chilled please ` stored normalised; a 123-char note cut to 80; pending-line edit → "Parcel · for kid"; ticket shows `> Kitchen note` rows with edit buttons; after Send kitchen the edit → 400 with the contract message; KOT rendered by agent 0.5.0 (`> No ice, Less sugar - chilled` / `please`); KDS card shows both notes in the note style. Order billed and closed (₹158).

## 2026-10-17 — Phase 3 #1 slice 5: packing charge on parcel orders (BE + FE agents in parallel)

Contract: `types/packing-charge.md`.

- [DECISION] Per-item, per-unit `MenuItem.packing_charge`, only on parcel orders (`Order.is_parcel`, default = no table) and only when `Tenant.packing_charge_enabled` (off by default). No flat per-order / carry-bag charge (consumer-forum risk). Shifting a takeaway onto a table turns parcel off (open bill re-priced, audited `order.parcel` `via: move_table`).
- [DECISION] GST: packing is part of the composite supply — added to each line's taxable value after discount and service shares (`taxable = net − bill-discount share + service share + packing`), taxed at the line's rate; never discounted, not in the service-charge base; 0 on NC lines. Bills with `packing_applied = false` are byte-identical to the old engine (fuzz test extended).
- [DECISION] `POST /orders/<id>/parcel/`: `Cap.ORDERS_WRITE`; when it would re-price an open bill it also needs billing rights (403 `bill_forbidden`, raised in review by the FE agent) and is online-only in the POS; otherwise queued offline as `order.parcel`. The POS disables the chip with the reason for roles that can't bill.
- [CODE_FACT] `InvoiceLine.packing_unit_charge` snapshotted on every `add_invoice_line`; `Invoice.packing_applied` set by `create_invoice_from_order` / `set_invoice_packing`. Lock order to re-price an order's open bills: `lock_order_open_invoices` → order → `assert_open_invoices_locked`.
- [DECISION] `Order.is_parcel` backfill: `db_default=False` + RunPython true only for active takeaway orders (closed orders stay false).
- [CODE_FACT] The POS ticket now reads `waiters_can_bill` + `packing_charge_enabled` from `GET /tenant/settings/` (was `/tenant/me/`); the ticket subtotal / dock and the offline bill estimate include the packing preview.
- [WORKAROUND] Editing model files in place can crash the shared dev `api` (gunicorn auto-reload) when an edit leaves an import broken — restart `docker compose up -d api` and migrate straight away.

Verification (lead, browser pane hidden → live API from the logged-in POS page + rendered pages): backend 597 tests OK (all gates), print agent 69 OK, web lint 0 / typecheck / 400 unit tests. Packing turned on for democafe for the test (restored off): ORD-0089 takeaway `is_parcel` true; ticket shows the pressed Parcel chip, Items ₹490 / Packing charge +₹20 / Subtotal ₹510; bill: biryani line packing 20 → taxable 460, tax 23.00, coconut 50 / 2.50, total ₹536 (+0.50); Parcel off on the open bill → ₹515, back on → ₹536; closed 2627-0054, receipt shows "Packing charge ₹20.00" before taxable value.

## 2026-10-17 — Phase 3 #1 slice 6: takeaway tokens (BE + FE agents in parallel)

Contract: `types/takeaway-tokens.md`. The pilot runs as a counter shop, so the call-out number matters.

- [DECISION] Every takeaway order gets `token_number` at create, per (tenant, branch, business date) — business date = `business_date_for(tenant, now)` (same cut-off as day close). Wraps at `Tenant.token_max` (default 999, 0 = never; DB check 0 or 9..9999); `tokens_enabled` default on. Not a fiscal series: gaps fine, no edit endpoint. Dine-in never; a takeaway shifted onto a table keeps the number but `token_label` becomes "".
- [CODE_FACT] `orders.TokenSequence` is locked (savepoint create + `select_for_update`, like `fiscal.DocumentSequence`) **before** `_next_order_number`, so takeaway creates on a branch serialise — which also ends the old duplicate `ORD-` number `IntegrityError` race — and `client_uuid` is re-checked after the lock (offline replays never take a second token).
- [CODE_FACT] `printjobs.services.token_payload(order)` feeds KOT / ADD-ON / CANCEL / `kot_move`; receipts carry `token_number` / `token_label`. Agent 0.5.0 prints `TOKEN n` double size after the station header on KOT-family slips and after the title on bills. Parsing digits uses `str.isdecimal()` (`"²".isdigit()` is true but `int("²")` raises).
- [CODE_FACT] Web: `lib/pos/tokens.ts#shownToken` is the single show rule (label, positive int, no table) for POS, KDS and receipts. An offline-created takeaway has no ticket page until it syncs (it's a `pendingTables` row), so "Token on sync" shows on the floor's queued tile; contract updated. Floor "Find token" searches the strip first, then `GET /orders/?token=N`. KDS new-order announcement now starts with the token.

Verification (lead, browser pane hidden → live API from the logged-in POS page + rendered pages): backend 618 tests OK (all gates), print agent 76 OK, web lint 0 / typecheck / 436 unit tests. Takeaways got Token 1 and 2; a `client_uuid` replay returned the same order + token; dine-in got none; `?token=2` → ORD-0094. Floor tile "#2 · ORD-0094 | Parcel · Ali" + Find token box; ticket badge "Token 2"; KOT rendered by agent 0.5.0 with `T O K E N   2` on top; KDS card "TOKEN | 2 | ORD-0094"; bill 2627-0055 receipt shows "TOKEN 2" under the header. Test orders 0093/0095 cancelled, 0094 billed.

## 2026-10-17 — Print agent 0.5.1: Bluetooth `method: rfcomm` (IOBluetooth)

Contract: `types/print-agent.md` § Bluetooth pairing → `method: rfcomm`.

- [WORKAROUND] On this macOS (Darwin 27) a generic "BlueTooth Printer" (SPP, PIN **1234** — `0000` fails) printed **nothing** through `/dev/cu.BlueToothPrinter` while `blueutil --is-connected` was `1`: raw `open('wb')` and pyserial both "wrote" every byte and the agent acked `printed`. Opening the SPP channel directly with IOBluetooth (`openRFCOMMChannelSync` → `writeSync` in MTU chunks) printed first time. New `bluetooth.method: rfcomm` (`rfcomm_transport.py`); `file` stays the default, so existing installs are unchanged.
- [CODE_FACT] The printer's SDP record moved its RFCOMM channel 2 → 1 between connections, so the channel is looked up from `device.services()` on every job (`bluetooth.channel` pins it). Every step returns an IOReturn: connect / channel open / write failures now **fail the job** instead of acking a blank slip.
- [CODE_FACT] IOBluetooth needs Bluetooth TCC permission for the *responsible* process. The Claude Code app has none (blueutil exits 134, SIGABRT); Terminal.app asks once and then works, so `rfcomm` shops run the agent from Terminal with `.venv-brew` (Python ≥ 3.10 — pyobjc 12 has no 3.9 wheels). Not yet: `MeelMate Print.app` (LaunchAgent binary, `--transport usb` hard-coded) bundles neither IOBluetooth nor a Bluetooth usage string.

Verification: print agent 95 tests OK (21 new, fake IOBluetooth backend). On hardware: agent 0.5.1 `--test-page` over rfcomm printed "MEELMATE / BT TEST OK"; agent online against the live API with `method: rfcomm`.

## 2026-10-17 — Print agent 0.6.0: Mac menu-bar app, printer status, POS print status (BE + FE agents in parallel)

Contract: `types/print-agent.md` § Mac app, `types/print-jobs.md` § Printer status + § POS print status.

- [DECISION] Mac app = Python + pyobjc AppKit menu bar (`mac_app.py` glue, `mac_support.py` logic), not Swift: it reuses the tested render/transport core, and the same core (`agent.py` loop, status file, `probe()`) ships to Windows next. The app never touches Bluetooth; the agent (`--run --status-file`) and helpers (`--list-bluetooth`, `--test-page`) are children of the app binary, so macOS asks for Bluetooth once for "MeelMate Print" (child → responsible process = app) and a Bluetooth abort never kills the menu.
- [DECISION] `is_online` = app up; new `printer_status` online | offline | unknown = the printer itself (probe every `printer_check_seconds`, default 30, and every job outcome). The loop no longer exits when the printer is missing: it heartbeats `offline` + reason and keeps polling; with no printer chosen (`transport: none`) it heartbeats `unknown` and does **not** poll, so it never claims jobs another printer could print. Server: `normalize_printer_status` (blank → online for old agents), computed `printer_online` / `printer_error`, heartbeat returns `shop`.
- [CODE_FACT] pyobjc turns every method of an `NSObject` subclass into a selector when the class is created: plain-Python helpers need `@objc.python_method` or the app dies at launch (`BadPrototypeError`). `tests/test_mac_support.py` imports `mac_app` so this fails in tests, not on a café Mac.
- [CODE_FACT] Menu-bar (`LSUIElement`) apps have no Edit menu, so Cmd+V does nothing in NSAlert text fields — `build_edit_menu()` installs a hidden one (the token is pasted).
- [WORKAROUND] A crashed / force-quit app would leave its agent child running, and the relaunched app would start a second one fighting over the printer: the child polls `os.getppid()` and exits when its parent changes (verified: `kill -9` app → child writes `stopped` and exits).
- [DECISION] Login item = `~/Library/LaunchAgents/com.meelmate.print.plist` (same label as the old AppleScript agent, so 0.6.0 replaces it; old job booted out unless we run under it). Written, never `bootstrap`ped while running (that would start a second copy); `KeepAlive {SuccessfulExit: false}` so Quit stays quit. `MEELMATE_PRINT_HOME` isolates dev/test runs (config, status, log; login item disabled).
- [DECISION] POS KOT strip groups the latest send by `created_at` (a retry resets `queued_at`); polling pauses while the tab is hidden (`usePolling`), so a hidden browser pane shows a stale "Printing" until it is visible again — not a bug.
- [WORKAROUND] Locally a stray `manage.py runserver` holds `127.0.0.1:8000` while docker's API is on `*:8000`: use `http://localhost:8000` (resolves `::1` first → docker; `[::1]` is not in `ALLOWED_HOSTS`).

Verification: print agent 153 tests OK (58 new); backend printjobs 77 OK (21 new) + tenant isolation 36 OK; web 459 unit tests, tsc, lint, build OK. Built `MeelMate Print.app` (27 MB, DMG 14 MB) run from `dist/` with `MEELMATE_PRINT_HOME` against local docker API: app + agent child up, heartbeat → "Demo Cafe", POS floor pill `Printer online`; a KOT job on ORD-0058 was claimed and acked by the app (dry-run printer), ticket strip `ADD-ON KOT 2 — Printed ✓`; network printer on a closed port → server `printer_status offline`, `printer_online false`, reason shown; `kill -9` the app → child exits, POS pill `Print app offline` after the 45 s window. Test jobs + test agent row deleted. Not verified here: menu-bar icon and native dialogs (no screen access from this shell), and a real Bluetooth print through the app (needs the café to click "Allow Bluetooth" once).

## 2026-10-18 — POS: banner flash every 8 s, closed ticket on receipt Back

Reported on bigdaycafe: floor "refreshes / blinks" now and then; after closing a bill, coming back lands on the table ticket with its items.

- [CODE_FACT] `useOfflineStatus` ran `runFlush()` every 8 s and set `syncing=true` even with an empty outbox, so `OfflineBanner` (in normal flow, above the topbar) mounted "Syncing…" for a frame and unmounted — every POS screen jumped down/up every 8 s. Measured locally with a MutationObserver: 3 flashes in 20 s before, 0 after. Fix: `runFlush` returns early when `pendingCount()` is 0 (stale `syncing` rows still count, so recovery still runs).
- [CODE_FACT] After the last bill closed, the ticket did `router.push('/pos/receipt/<id>')`; the receipt's Back is `router.back()`, so it returned to the finished ticket (items, nothing editable). Now `router.replace` — Back from that receipt goes to the floor. The backend already frees the table (`try_finalize_order_after_invoice_close`); floor tile shows FREE.

Verification: web 459 unit tests, tsc, eslint OK; local POS (democafe): T7 → add item → Bill all → Pay due · close → receipt → Back → `/pos/floor`, T7 `free`.

## 2026-10-18 — POS ticket: fits the screen, no letter tiles

Reported: menu tiles show a big letter box ("A", "G") when a dish has no photo, and after adding items the cashier had to scroll the page to reach Send kitchen / Bill.

- [DECISION] Menu tiles show no placeholder when the photo is missing or fails to load — just name + price. `PosThumb` takes `fallback={null}` for that (category rail keeps its letter). Tiles, grid gap and toolbar tightened; the seat picker is hidden when the only option is "No seat" (takeaway).
- [DECISION] Above 860px the ticket page is a fixed-height shell (`.app-shell--ticket`): topbar + notices take what they need, the three columns fill the rest and scroll on their own, and the ticket's `.actions` row is `position: sticky; bottom: 0` inside `.ticket-check`. ≤ 860px is unchanged (`.pos-dock`).
- [CODE_FACT] Ticket line price moved beside the name (row 1), buttons on row 2: pending lines (qty + note + discount + void) used to push the price onto a third row.
- [WORKAROUND] The columns must stay `position: relative`, not `static`: with `static`, the `.sr-only` labels (absolute) inside `.ticket-check` escape its scroll box and make the whole page scroll.

Verification: web 459 unit tests, tsc, eslint OK; local POS (democafe) at 1366×768 and 1280×720: page scrollHeight = viewport, Send kitchen / Bill visible with 7 lines on a takeaway; broken image URLs → tile without a letter box; 768×1024 and 375×812 keep the dock, no sideways scroll.

## 2026-10-18 — Printer control #5: bills-only switch

Asked on bigdaycafe: the counter printer should print bills only (kitchen reads the KDS). `Tenant.print_kot_on_send` / `print_bill_on_close` already gated enqueue, but nothing could change them except Django admin.

- [DECISION] The switches live on `PATCH /print-jobs/settings/` (owner/manager, `Cap.PRINT_SETTINGS_WRITE`), not `/tenant/settings/`: they belong with the printer prefs on Admin → Printer → **What prints**. Tenant keys are audited `print.settings.update` (`object_type: "tenant"`, only when changed); the timeout change is now audited too.
- [DECISION] POS gate split: `usePosPrintGate("printer")` (pill) = Printers module && (bill || KOT switch); `usePosPrintGate("kot")` (ticket strip) = module && KOT switch. Before, a bills-only shop lost its printer pill.
- [DECISION] Admin → Printer warns when KOTs are off and the shop has no `orders.kds` (the kitchen would get nothing). Drawer kicks ignore both switches.
- [CODE_FACT] Local tests: `docker exec -e DJANGO_DB_NAME=<own> meelmate-api-1 python manage.py test …` (`local_settings.py` points at host `db`, so tests cannot run from the host venv).

Verification: backend printjobs 84 tests OK (7 new, `test_print_settings.py`); web `printStatus.test.ts` 9 OK (1 new), tsc, eslint OK. Local admin (democafe) → Printer: What prints panel, unticking KOT saved `print_kot_on_send=false` + audit row `{before: true, after: false}`; ticked back on.

## 2026-10-18 — Printer control #4: Printers module auto-on

bigdaycafe printed for days with `hardware.print` off, so Admin → Printer was hidden while its print app worked.

- [DECISION] A **new** `PrintAgent` row (first heartbeat `update_or_create` / first poll `get_or_create` → `created`) switches `hardware.print` on via `enable_tenant_feature` and audits `plan.modules.auto_enable` (no actor). Not on every heartbeat: superadmin's "off" must stick for apps already installed. Chosen over refusing print jobs while off (BRAIN's server-gating follow-up) because that would stop a pilot shop that already prints.
- [CODE_FACT] `enable_tenant_feature` returns `False` for a shop with no plan (`list_enabled_features` = [] there); forking a plan would invent a preset.
- Existing shops with agents and the module off are not migrated; the superadmin printer view (#1) will flag them.

Verification: backend printjobs + core 256 tests OK (5 new, `test_printers_auto_on.py`).

## 2026-10-18 — Printer control: remove an old printer

bigdaycafe's Printer page kept `cafe-main` and `diag-only` (offline for days, catch-all) with no way to drop them.

- [DECISION] `DELETE /print-jobs/agents/<id>/` (owner/manager) refuses an online agent with 409 `agent_online`: a running app would re-create the row on its next heartbeat (and, as a new row, re-trigger Printers auto-on). Hard delete is fine — presence data, not money; the audit row keeps `agent_id`, label, version, last seen. Jobs keep `claimed_by` (plain string).
- [CODE_FACT] One offline agent and no live one makes the topbar/POS pill say "Print app offline" (`printerPillState`), so stale rows also mislead the POS — another reason to remove them.

Verification: backend `test_agent_delete.py` 5 OK + tenant isolation 36 OK; web tsc, eslint OK. Local admin (democafe): stale test agent → bin button → confirm → row gone, topbar badge back to "Set up printer" on its next 15 s poll.

## 2026-10-18 — Printer control #1: superadmin sees each shop's printers

Superadmin could mint print tokens but not see whether a shop's print app ran.

- [DECISION] Summary on every ops shop row (`agents_summary`, one query per shop like the existing owner/features lookups) + a read-only `GET /ops/tenants/<id>/print-agents/` reusing `PrintAgentSerializer` (it never reads `request.tenant`). Managing stations / removing apps stays shop-side.
- [DECISION] The shop detail gets a **Printers** tab (`OpsShopPrinters`); Superadmin → Printer cards link to it with `?tab=printers` (read from `window.location.search` in an effect, not `useSearchParams`, so the page needs no Suspense boundary). "Turn on Printers" sends the *saved* modules + `hardware.print`, never the Modules tab's unsaved toggles. This covers existing shops that print with the module off (#4 only fixes new agents).

Verification: backend `test_ops_printers.py` 4 OK + ops 18 + tenant isolation 36 OK; web `opsPrinterLine.test.ts` 5 OK, tsc, eslint OK. Local superadmin (democafe, Printers switched off, two test agents): card "1 running · 1 offline · Printers module off" → Printers tab lists both with printer status → Turn on Printers → warning gone, modules back to the original six; test agents deleted.

## 2026-10-18 — Printer control #3: copies per print kind (superadmin, agent 0.7.0)

Asked: superadmin sets how many copies each print makes. Before, only KOT / move slips had copies (1–3, typed into the shop PC's `config.yaml`).

- [DECISION] Shop-level `Tenant.print_copies` JSON (bill, kot, credit_note, z_report; 1–3), not per branch / station: one number per kind is what was asked. `kot_move` follows `kot`. Superadmin-only `GET|PATCH /ops/tenants/<id>/print-copies/` (audited `print.copies.update`); shops read it on `/print-jobs/settings/`.
- [DECISION] Back-compat: payloads carry `copies` only once superadmin saved the shop's copies (saving stores all four). Until then a café's `kot_layout.copies` keeps working; after, the server wins.
- [DECISION] Copies only on originals: `with_copies` skips `is_duplicate` payloads (reprints print once) and `_as_duplicate` drops `copies` when an unprinted original is demoted. The agent also prints a DUPLICATE once whatever `copies` says.
- [DECISION] Bill copy labels follow CGST Rule 48(2) (a service invoice is issued in duplicate): ORIGINAL FOR RECIPIENT / DUPLICATE FOR SUPPLIER / EXTRA COPY, instead of the "Customer copy / Shop copy" first proposed in chat. Single copy = no line, so existing receipts are unchanged. Only one ORIGINAL is ever issued, matching receipt.md.
- [CODE_FACT] `Tenant.print_copies` has `db_default` `{}` (`models.Value({}, output_field=JSONField())` → `DEFAULT '{}'::jsonb NOT NULL`), so old code can insert tenants during a deploy. Locally the running gunicorn picked up the model before `migrate`: one 500 (`UndefinedColumn`) on a polled ops request in that gap — apply migrations right after adding a field.
- [WORKAROUND] The in-app browser pane was hidden while verifying, so real clicks failed ("not compositing frames"); the Save button was triggered with a DOM click and the result checked in the DB.

Verification: backend `test_print_copies.py` 6 OK; print agent 161 OK (7 new `CopiesTests`, run with `.venv-brew` so the AppKit import test runs too); web `printCopies.test.ts` 3 OK, tsc, eslint OK. Local superadmin (democafe + running 0.6.0 test agent): copies panel → Bill 2 → update warning names the agent → Save → DB `{"bill": 2, "kot": 1, "credit_note": 1, "z_report": 1}` + audit row (actor superadmin); Admin → Printer shows "Copies (set by MeelMate support): Bill 2 · …" and the same warning. Reset to `{}`, test agent deleted. Not done: building/signing `MeelMate Print.app` 0.7.0 and the Windows build.

## 2026-10-18 — Mac print app 0.7.0 built; local agent config off the old URL

- Built `dist/MeelMate-Print-0.7.0.dmg` (15 MB) + `.zip` with `./build.sh` (generic, no baked token; tests run first). The bundled binary's `--preview` of a `copies: 2` bill prints ORIGINAL FOR RECIPIENT then DUPLICATE FOR SUPPLIER. Not installed on this Mac: it runs bigdaycafe's live `macbookair` agent.
- [WORKAROUND] `print-agent/macos/config.yaml` (gitignored, real token, `agent_id: cafe-main`) still had the old `http://api.meelmate.in:8000/api/v1` (port closed) — likely why `cafe-main` went offline on 2026-10-17. Now `https://api.meelmate.in/api/v1`, the same as `DEFAULT_API_BASE` and the installed app's config. The repo examples already used the new URL.

## 2026-10-18 — Superadmin printer map; shop Admin → Printer read-only

Asked: the Admin → Printer page (stations, "everything not printed by a station agent", assign dialogs) was confusing; superadmin should map each printer to what it prints, and the shop owner only sees the list with a live dot.

- [DECISION] Superadmin → shop → Printers is "printer → tick what it prints": Bills (also credit notes + Z) · Cash drawer (needs Bills) · KOT · one tick per KOT section (categories). Each tick goes to one printer per branch; ticking it elsewhere moves it. One Save for the whole map (`PUT /ops/tenants/<id>/printer-map/`, whole-map semantics). Stations stay as internal plumbing the UI never names. Chosen over "action → printer dropdowns" by the owner.
- [DECISION] Shop side is read-only: printer list + live dot + "Prints: …", plus Failed/Completed slips with Retry (kept so staff can reprint without calling support). Shop writes to agents/stations/settings → 403 `managed_by_support`; `Category/MenuItem.print_station` read-only on the shop catalog API. KOT split by category moved from Admin → Menu to superadmin KOT sections.
- [DECISION] After the first map save the shop is **managed** (`BranchPrintSettings.routing_managed`): a job whose station has no printer is not created; printers with nothing ticked are `PrintAgent.prints_nothing`; a newly connected print app starts as print-nothing. So there are no catch-all printers left: a slip whose printer is offline waits → Failed slips → Retry, instead of bills landing on the kitchen printer. Never-saved shops keep the old zero-setup behaviour.
- [CODE_FACT] The first save splits a station that is both receipt and default kitchen, creates Bills/Kitchen stations on demand, and clears category/item codes that pointed at a Bills/Kitchen station (they would otherwise keep printing on the bills printer while the map shows them as plain KOT). Audited `print.map.update` with `cleared_codes`.
- [CODE_FACT] `GET printer-map` always returns a map PUT accepts unchanged (role collisions → first printer, online first), so Save on a never-saved shop locks today's routing in.
- [CODE_FACT] Version warnings (modifiers < 0.5.0, copies < 0.7.0) skip printers set to print nothing.

Verification: backend full suite 698 OK (34 new in `test_printer_map.py`; lockdown tests rewritten to set up through services/ops endpoints); web 491 tests, tsc, eslint, `next build` OK. Local democafe (3 test agents: counter-pc 0.7.0, kitchen-pc 0.7.0, old-mac 0.3.0 offline): map showed "Not saved yet", ticking KOT on kitchen-pc moved it off counter-pc ("Moved from counter-pc"), Save → DB `counter-pc → bills`, `kitchen-pc → kitchen`, `old-mac` prints nothing, both branches `routing_managed`, drawer on pin 0. Admin → Printer shows "Prints: Bills, Cash drawer" / "KOT" / "Nothing", no edit controls. Phone width: no horizontal scroll. meelmate-app (RN) makes no calls to the locked endpoints (grep).

## 2026-10-18 — Superadmin Enquiries: status labels overlapped

- [CODE_FACT] Enquiry cards sit in `.admin-card-grid` (min 180px) → ~200px cards, so a 4-column status picker gave each button ~42px; "Contacted"/"Converted" need ~59px and single words can't wrap, so they overlapped. Picker is now 2×2 by default and 4-across via `@container (min-width: 17rem)` on `.enquiry-card-actions`.
- [CODE_FACT] `.enquiry-card-actions { align-items: stretch }` never applied: the later `.admin-entity-card-actions { align-items: center }` has equal specificity. Override is now `.admin-entity-card-actions.enquiry-card-actions`. Same trap for any card-specific override of `.admin-entity-card-*` declared earlier in `workspace.css`.

## 2026-10-18 — New shops start empty; menu photos broken on staging

Reported: menu item photos show the browser's broken-image icon, and a newly created shop already lists tables and menu items without anyone pressing "Load demo".

- [CODE_FACT] `POST /ops/tenants/` always loaded the Kerala demo pack (twice: inside `provision_trial_tenant` and again in the view) — menu, tables T1–T8, stock and demo staff `cashier`/`kitchen`/`waiter` with the shared password `pass12345`, on every real shop.
- [DECISION] Demo pack is opt-in on create: body `seed_demo: true` (superadmin → New shop → "Load Kerala demo" tick, off by default). Default branch + tax profiles still come with every shop. Load/Clear demo on the shop page unchanged.
- [CODE_FACT] `provision_trial_tenant(seed_demo=True)` stays the default: ~300 backend tests (and `bootstrap_pos_demo`) use it as a seeded-shop fixture. Only the ops endpoint passes `seed_demo=False`.
- [CODE_FACT] Staging `/media/*` is answered by gunicorn (`server: gunicorn`, `via: 1.1 Caddy`) on both `api.meelmate.in` and `meelmate.in`: the droplet's `/etc/caddy/Caddyfile` has no `(media)` block from `deploy/Caddyfile.example`, and since 5baad53 (2026-10-17) Django doesn't serve media in production (`SERVE_MEDIA = not PRODUCTION`). Every uploaded/seeded photo 404'd. Fixed on the droplet the same day: `(media)` snippet added after the global block and `import media` in `meelmate.in, www.meelmate.in` and `*.meelmate.in` (the wildcard block also serves `api.meelmate.in`; the droplet has no separate api block, unlike `Caddyfile.example`). `MM_MEDIA_ROOT=/srv/meelmate/media` via drop-in `/etc/systemd/system/caddy.service.d/meelmate-media.conf`; backup at `/etc/caddy/Caddyfile.bak-media`. Verified: real PNG → 200 from Caddy; missing file → 404 `server: Caddy` on api, apex and a café host.
- [DECISION] Admin menu photos (item cards, category rows, edit previews) use `AdminThumb`: on load error it shows the existing placeholder instead of the broken-image icon, like `PosThumb` on POS.
- [WORKAROUND] Locally `127.0.0.1:8000` is still another project's runserver (`~/Projects/ila-foundation`) and `web/.env.local` points there; use `localhost:8000`.

## 2026-10-18 — Shop public page + Nut.Mug menu pack

Asked: a landing page for the Nut.Mug shop (production code `nutmug`) and its menu seeded from their Instagram.

- [DECISION] `{slug}.meelmate.in/` is the shop's public page when `Tenant.public_page.enabled` (JSON, `db_default {}`), otherwise staff login as before. Web middleware now **rewrites** `/` → `/shop` (server-rendered); `/shop` redirects to `/admin/login` when the API says 404. Staff login link in the footer. Contract `docs/v2/types/shop-page.md`.
- [CODE_FACT] `GET /api/v1/public/shop-page/` (`public-shop-page`, added to `PUBLIC_ENDPOINTS`) exposes only name, page text, address, phone, FSSAI and the active menu (no ids, GSTIN, tax or cost). 404 `page_not_published` when off or suspended. Throttle `shop_page` 600/min: the caller is the web server, one IP for every shop.
- [CODE_FACT] Next 15's fetch cache stores only 200 responses, so `fetch(..., { next: { revalidate } })` kept serving a page after it was switched off. `/shop` caches the parsed result (page or "off") with `unstable_cache` for 60 s, and errors are not cached.
- [WORKAROUND] In local Docker the web container can't reach `127.0.0.1:8000`, so set `API_INTERNAL_BASE=http://api:8000/api/v1` (server-only). Production uses the public API URL.
- [DECISION] Client menus ship as packs (`backend/apps/core/shop_packs/<pack>.py`, `manage.py seed_shop_pack <pack> --slug <shop>`). Packs are idempotent and leave existing items alone unless `--update`. They soft-clear the Kerala demo first (menu, stock, recipes, supplier, the `pass12345` demo staff) but keep tables (`clear_kerala_cafe(keep_tables=True)`). The page and the address fields are filled only when blank. A test keeps pack slugs disjoint from Kerala demo slugs, so a later "Clear demo" can't switch off client items.
- [CODE_FACT] Nut.Mug pack: 75 items in 13 categories, transcribed from the shop's printed menu card (the user sent photos after Instagram/Maps turned out to have no price list). Size and type options cover mandhi Quarter/Half/Full, biriyani Half/Full and kothu porotta Egg/Chicken/Beef. Shakes and mojitos are separate items ("Strawberry shake" vs "Strawberry mojito") so bills and KOTs aren't ambiguous. Phone 7306809124 (the card also lists 9846377668; one number keeps `tel:` valid). Left out because the card shows no price: Malabar snacks, ice cream scoops, Instagram counter snacks. Shops made before the demo became opt-in carry the Kerala demo, so the pack's clear matters on production.

Verification: backend full suite 711 OK (+12 in `test_shop_page.py`, isolation suite includes the new public route); web typecheck/lint/542 unit tests/production build OK (frontend agent). Browser (local nutmug): hero, about, menu with veg marks and option chips, visit cards, footer; 375 px with no horizontal scroll and one h1. A page that is off redirects to login on a shop host and 404s on a preview.

## 2026-10-18 — Menu prices include GST (shop switch)

Asked: a shop option so tax comes out of the price instead of being added on top.

- [DECISION] Shop switch `Tenant.prices_include_tax` (default off, `db_default`), PATCHed on `/tenant/settings/` like the packing switch (owner/manager, audited `tenant.settings.update`, also on `/tenant/me/`). Copied to `Invoice.prices_include_tax` when the bill is made, so toggling only changes **new** bills; open bills keep their maths and closed ones are never recomputed. Contract: tax-profile.md § Tax-inclusive prices, billing.md § Tax maths 6b.
- [DECISION] Inclusive mode treats every money input as tax-inclusive (price, item discount, fixed bill discount, fixed service charge, packing). The engine keeps the discount/service allocation as-is and backs GST out of each line's gross: half = round(gross × rate/2 ÷ (100 + rate)), taxable = gross − tax. So taxable + tax == gross exactly, CGST == SGST, and re-taxing the taxable is within a paisa (tested over ~1,000 price/rate pairs). Percent discount/service give the same totals as the exclusive maths on the ex-tax price.
- [CODE_FACT] All downstream values (rate summary, day report, cash desk, credit notes) read stored line `taxable_value` / GST, so they need no change. `invoice.subtotal` is tax-inclusive on these bills.
- [DECISION] Receipt payload gets `prices_include_tax` and, for non-composition INR bills, `legend = "Prices are inclusive of GST"`. Deployed print agents (0.7.0) already print the legend slot, so no agent release is needed. Web POS bill panel: "Sub total (incl. GST)", "Incl. CGST/SGST" without "+", no taxable-value row. On-screen receipt: "Sub total (incl. GST)" and "GST included".

Verification: backend `apps.billing` / fiscal / cashdesk / packing 161 OK + core / reporting / orders / audit / sync 376 OK (run serially: `--parallel 4` hits `OperationalError('the connection is closed')` in random core tests, which this change didn't cause); new `billing/tests/test_inclusive_tax.py` 13 OK. Web: typecheck, eslint, vitest (`inclusiveTax.test.ts` + packing + shopProfile, 40 OK). Browser (local democafe): switch saves; a ₹220 biryani billed ₹220.00 (taxable 209.52 + 5.24 + 5.24) and the receipt shows "GST included". The test bill was discarded and the switch turned back off.

## 2026-10-19 — Admin sidebar: no "Setup" after setup

Asked: once a shop is set up, don't show the Setup link in the Admin sidebar.

- [CODE_FACT] "Setup" (`/admin`) was a static sidebar link; for a finished shop `/admin` only redirects to `/admin/dashboard`, so the link did nothing useful.
- [DECISION] `AdminShell` asks `GET /onboarding/` once per shop per page load (`useSetupFinished`) and shows Setup only when it answers `all_required_done: false` and `dismissed: false`. Unknown or failed → hidden (the dashboard still sends an unfinished shop back to `/admin`). There is still no web UI for `POST /onboarding/restore/`.

## 2026-10-19 — "Not GST registered" regime (GST off for a shop)

Asked: can a shop turn GST off from Admin, and is offering that legal for MeelMate?

- [DECISION] Yes, as a fourth tax regime, not a bare on/off switch: `Tenant.TaxRegime.UNREGISTERED` ("Not GST registered (no GST)") in Admin → Shop profile → Tax type. Small cafés under the registration limit (₹20 lakh/yr for restaurant service; ₹10 lakh in special-category states) are not registered and must not collect GST (CGST Act s.32), so a POS has to support them. Every Indian POS does.
- [DECISION] Guardrails so the option can't double as tax suppression: (1) it is a shop-level legal status, never per bill; (2) an unregistered shop can't have a GSTIN (shop or branch), so a registered shop has to clear its GSTIN on purpose to pick it; (3) closed bills keep their snapshot; (4) every change is audited as `tenant.legal_profile.update`. MeelMate must never ship bill deletion, a second "unreported" series or hidden sales. That is where a software maker can be pulled in (CGST Act s.122(3)(a), aiding or abetting, up to ₹25,000 per offence), not by offering a legitimate regime.
- [CODE_FACT] Unregistered reuses the composition path: `Tenant.NO_TAX_REGIMES` drives `tax_context()["no_tax"]` (tax 0, `document_type = bill_of_supply`, `BS` number series). Receipt title is `BILL`, `supplier.gstin` is "", no legend, no "inclusive" legend. Print agents and the RN app already hide GST rows on `bill_of_supply`, so no agent release is needed.
- [CODE_FACT] Migration core 0023 (choices only). Locally the Compose API needed `migrate core` + `docker compose restart api` before the new option showed up (gunicorn doesn't reload).

## 2026-10-19 — Waiter-wise orders, sales and money collected

Asked: a shop has 2+ waiters with their own logins; filter orders by waiter, see each one's daily orders and evaluate their money.

- [DECISION] Sales belong to whoever **took the order** (`Order.taken_by`, copied to `Invoice.taken_by` when the bill is made); money belongs to whoever **recorded the payment** (`Payment.received_by`). A waiter who never bills has sales but no cash; a counter cashier has cash for everyone's tables. Nullable FKs, SET_NULL; older rows show as "Not recorded". Migrations orders 0013, billing 0011.
- [CODE_FACT] Who is recorded comes from one helper, `acting_staff(request)` (`apps/core/staff_attribution.py`): an authenticated member of `request.tenant`, else `None`. `client_uuid` / `Idempotency-Key` replays never change it, so offline replays keep the original person.
- [CODE_FACT] `GET /reporting/staff/` (owner/manager, day-report params) groups in 4 queries + 1 user lookup regardless of staff count; totals reconcile with `GET /reporting/day/` (sales, bills, payments by method, tips), tested per branch. `GET /reporting/staff/me/` = today's own row for floor roles (POS "My day" chip). Filters `?taken_by=<uuid>|me|none` on orders and invoices.
- [DECISION] POS floor **Mine** shows my tables and takeaways **plus free tables** (seat new guests without leaving Mine); other waiters', reserved and blocked tables drop out. Floor now loads `GET /orders/?active=1` once and splits takeaways on the client.
- [CODE_FACT] The invoice selector now `select_related`s the tenant: bill history ran one extra query per bill.
- Out of this slice: reassigning an order to another waiter, waiter name on printed bill/KOT (agent release), refunds netted per waiter.

## 2026-10-19 — Small shop preset + admin pages as plan modules

Asked: a small shop needs only Dashboard, Tables, Menu management, Staff, Reports, Printer (kitchen screen on); the other pages should be switchable per shop from superadmin.

- [DECISION] Seven always-on Admin pages became plan modules (`group: "page"`): `tables.reservations`, `staff.shifts`, `billing.bills`, `billing.day_close`, `reports.audit`, `settings.shop_profile`, `settings.tax`. Account stays always on (own password). Superadmin shows them under **Admin pages**.
- [DECISION] `small` = `billing.pos` + `orders.kds` + `tables.floor` + `hardware.print`, no page modules. `counter` keeps the pages counter shops always had. `big` = all.
- [CODE_FACT] Migration core 0024 switched the page modules **on for every existing plan** (pages needing a module the plan lacks stay off), so no shop lost a page. Shops created as "small" before today now read as "custom".
- [CODE_FACT] Gating is UI-only like the other modules (Admin nav + deep-link redirect, dashboard Shifts tile, POS Day/Bills buttons and pages). Onboarding drops the Shop profile step when that page is off, so GSTIN / tax type is then superadmin's job.
- [WORKAROUND] `test_printers_auto_on` provisioned the default preset to get "Printers off"; it now passes `features={"billing.pos", "orders.kds"}` since small has Printers on.

## 2026-10-19 — Admin sidebar keeps its scroll position across pages

Reported: picking a link low in the Admin sidebar scrolled the sidebar back to the top, so reaching the next link meant scrolling down again.

- [CODE_FACT] Every admin page wraps its own `AdminShell`, so a sidebar click remounts it, and it shows "Loading…" until the session and `/tenant/me/` features arrive. The scroll-restore `useLayoutEffect` keyed on `[pathname, navCollapsed]` ran while `navRef` was still null and never ran again, so the new sidebar always started at 0.
- [WORKAROUND] The effect now also depends on `navMounted` (session ready + token + features ready) and `navOpen` (mobile overlay), so it restores `persistedNavScrollTop` once the nav is actually in the DOM. Moving `AdminShell` into a layout so it never remounts would also remove the per-page "Loading…" flash, but that touches all 23 pages.

Verification: web tsc OK. Local admin (1024×768): sidebar scrolled to 851 → clicked Bills & refunds → the new page's sidebar was still at 851 with the link highlighted in place.

## 2026-10-19 — Item "Not available" switch + bulk on/off

Asked: when an item runs out (or can't be made for any reason), switch it off quickly, one by one or all at once, and switch it back on just as easily.

- [DECISION] New `MenuItem.is_available` (default true, `db_default`), separate from `is_active`. `is_active=false` stays "removed from the menu" (soft delete, hidden). `is_available=false` = still listed but can't be ordered right now. Shop-wide, like the menu. No per-branch or per-variant flag yet.
- [DECISION] UI word is **"Not available"**, not "Sold out". The owner pointed out it's not always sold out (no stock, cook away, seasonal, machine down), and "not available today" is what Indian staff already say. Code uses `isUnavailable` and the error code is `item_unavailable`. An optional reason chip (Sold out / No stock / Not today) is listed as a follow-up.
- [DECISION] One bulk endpoint `POST /catalog/items/availability/` with exactly one scope (`item_ids` ≤500 | `category_id` | `all`). Only active items. Fails the whole call (404 + `details.item_ids`) if any id isn't an active item of the shop. Idempotent. One audit row per call that changes something. Single-item PATCH `is_available` is audited through `catalog.item.update` (added to `_ITEM_AUDIT_FIELDS`). Write is `Cap.CATALOG_WRITE` (owner/manager). POS-side toggling for cashiers is a follow-up and needs its own cap.
- [CODE_FACT] `add_order_line` didn't check `is_active` at all: a removed item could still be added through the API or a stale cached POS menu. `assert_item_orderable` now covers both flags (`ItemUnavailableError(ValueError)` → 400 `item_unavailable` with `details.menu_item_id`). It also blocks qty *increases* in `set_line_quantity`. Lines already on an order still fire, bill and pay. Offline replays of a now-off item fail with the same clear message.
- [CODE_FACT] The Plan-modules switch CSS (`.plan-module-switch`) positions the knob against the label, so it only works when the label is exactly the track. The menu card switch sets `position: relative` on its track.
- [WORKAROUND] Another chat's dev server held port 3000 and the shared `web/.next`, so verification ran on an rsync'd copy of `web/` in the scratchpad (own `.next`, node_modules symlinked) on port 3001 (in the CORS allowlist), against the Compose API on :8000. The temporary `launch.json` entry was removed afterwards.

Verification: backend `apps.catalog.tests.test_item_availability` 14 new tests; catalog + orders 225 OK; full suite 769 with 4 failures, all `printjobs.test_printers_auto_on` ("hardware.print unexpectedly found"), from the uncommitted plan-modules work in `core/plan_modules.py` + core 0024, not this change. Web tsc + eslint clean, vitest 46 files / 493 tests OK (new `menuAvailability.test.ts`). Local admin (democafe): one switch → card red "Not available" and status line; ticked 3 → bulk Not available → "3 items marked not available", chips All 18 / Available 14 / Not available 4, survives reload; "Mark all not available" asks first (cancelled). POS ticket: the 4 tiles show "Not available" and are disabled, the rest tappable. Restored with bulk `all: true` → 4 updated, 0 left off.

## 2026-10-19 — Admin sidebar stays on screen between pages (no white flash)

Asked: clicking a sidebar link blanked the whole admin to a white "Loading…" before the next page appeared. Only the content area should show loading.

- [CODE_FACT] Every admin/superadmin page wrapped its own `<AdminShell>` / `<OpsShell>`, so each navigation unmounted the shell. The new shell's `useAdminSession` / `useTenantFeatures` started `ready: false`, so it rendered the full-screen `.login-stage` "Loading…" until the session and `/tenant/me/` came back. That was the flash.
- [DECISION] The shell now lives in `app/admin/layout.tsx` and `app/superadmin/layout.tsx` through `WorkbenchLayout` (`components/admin/WorkbenchLayout.tsx`), so it stays mounted across navigation. Pages no longer wrap a shell, and `OpsShell` is gone. Routes that render without the workbench are listed in `isBareWorkbenchRoute`: `/admin/login`, `/superadmin/login`, `/admin/bills/credit-note/*`. **A new bare route under /admin must be added there.** A new admin page needs no wrapper.
- [DECISION] `app/admin/loading.tsx` + `app/superadmin/loading.tsx` render `WorkbenchPageLoading` (a skeleton) inside the content area while the next page loads. The header, sidebar, page title and active link update right away.
- [CODE_FACT] The remount used to refresh shell data on every page, so that refresh is now done on purpose, keyed by pathname. `useTenantFeatures(enabled, refreshKey)` refetches in the background and keeps the last list (no "Loading…"). `useSetupFinished(..., refreshKey)` re-checks until setup is finished, so "Setup" leaves the nav after Skip/finish. `LowStockBanner` reloads per pathname too.

Verification: web tsc + eslint clean, vitest 586 OK. Local admin: tagged the `.admin-header` node, then Dashboard → Menu management → Stock. Same node every time, zero `.login-stage` renders, the skeleton showed in the content area only while dev compiled, active link and title followed. Superadmin Overview → All shops: same result. No console errors.

## 2026-10-24 — Mazak Arabic Restaurant enquiry pack

- [DECISION] Mazak (Kalankavu, Pandikad Road) is a small restaurant that wants **cashier billing and reports only**. It fits the `counter` preset (billing + printers + bills / day close pages; no kitchen screen, tables or stock). Set the printer to bills only.
- [CODE_FACT] Pack `mazak` (`backend/apps/core/shop_packs/mazak.py`) has 16 items: Chicken / Alfaham / Peri peri / Kanthari mandhi, mandhi rice, **Chicken Madhooth** (the shop's own name), Alfaham ×3, extras and drinks. Portions are Quarter / Half / Full variants. **Prices are estimates** taken from Nut.Mug's card, because there is no menu card yet. The page is off and prices are hidden.
- [WORKAROUND] Pack item slugs must not reuse the Kerala demo's slugs (`test_pack_slugs_never_collide_with_kerala_demo`), so the drinks are "Sulaimani tea" and "Lime juice", not `sulaimani` / `lime-soda`.
- [CODE_FACT] `tenant.public_page` stores only the keys that differ from `PAGE_DEFAULTS`. Read it through `page_settings()`, not by indexing.

Verification: `apps.core.tests.test_shop_page`, 13 tests OK (new `test_mazak_pack_keeps_page_off_and_prices_hidden`).

## 2026-10-24 — Quick bill (counter mode): backend

Contract `quick-bill.md` (API sections). Frontend built in parallel.

- [CODE_FACT] `POST /orders/quick-sale/` (`orders/quick_sale.py` + view) chains the existing services in one `transaction.atomic()`: `create_order` (new `is_parcel` kwarg; `None` keeps "takeaway = parcel", the counter passes the body's value, default false) → `add_order_line` per row (items/variants loaded tenant-scoped in two queries, 404 with `details.menu_item_id` / `variant_id`) → `pay`/`bill`: `send_to_kitchen` only when `orders.kds` or `print_kot_on_send` → `create_invoice_from_order(client_uuid)` → `expected_total` ≠ total → 409 `total_changed` → `pay`: `record_payment` (key `qs:<client_uuid>` else `qs:<invoice id>`, skipped at 0 due) + `audit_payment` + drawer kick + `close_invoice` + `audit_close`. Any error rolls back order, token counter, KOT, bill, payment, audits and print jobs.
- [CODE_FACT] Replays: a used `client_uuid` → 200 `meta.replayed: true` with the first sale. Two races are covered: `create_order` returning a sale committed while waiting on the token lock (detected by the order already having lines) and the unique `(tenant, client_uuid)` insert error on a shop without tokens.
- [DECISION] The pre-bill print job (`printjobs.enqueue_pre_bill_if_enabled`) is linked to the **order only** (`invoice_id` null), so `agent_issued_bill_original` / `claim_bill_original_from_agents` never see it and the tax invoice at close is still the ORIGINAL. Belt and braces: an `is_provisional: true` payload never holds the original, is never demoted to DUPLICATE (claim / retry) and never gets `copies`. Rendered a real payload through the Mac agent: PRE-BILL title, token, no `OPEN-` number, UPI QR.
- [CODE_FACT] `GET /billing/invoices/unpaid/` = `billing.selectors.list_unpaid_invoices` (open, `scope_to_branch(request.branch)`, oldest first, cap 100). The order comes from `Order.invoice`, else a line's order (split bills, Postgres `DISTINCT ON`); 7 queries whatever the count. `POST /billing/invoices/<id>/settle/` locks the bill, recalculates, checks `expected_due`, pays the due with key `settle:<id>` and closes; an already-closed bill → 200 `meta.already_closed: true`, void → 409 `invoice_void`.
- [CODE_FACT] Test numbers for the POS estimate (`test_quick_sale.QuickSaleTaxTotalsTests`): 3 × 12.00 @ 5 % + 25.00 @ 18 % → regular 67.00 (exact 67.30, round-off −0.30); tax-inclusive 61.00 (tax 5.54); composition 61.00 (bill of supply); parcel with 5.00 packing on the 18 % item → 73.00 / 66.00 / 66.00.

Verification: backend `apps.orders.tests.test_quick_sale` 34 + `apps.billing.tests.test_settle_unpaid` 16 new tests; full suite 820 OK (`docker exec -e DJANGO_DB_NAME=mm_quickbill meelmate-api-1 python manage.py test`, includes other sessions' uncommitted work); `makemigrations --check` clean (no model change).

## 2026-10-24 — Quick bill (counter mode): POS screen

Asked: a simple counter mode for small shops (waiter writes on paper, cashier bills at the counter), then "bill first, payment later" in the same screen. Contract `quick-bill.md` § POS.

- [CODE_FACT] `/pos/counter` (`app/pos/counter/page.tsx`): the cart lives on the device until Cash / UPI / Card (`action: "pay"`), **Print bill · pay later** (`bill`) or **Open as ticket** (`hold` → `/pos/ticket/<id>`). Pure helpers in `lib/pos/quickBill.ts`: cart merge (same item + size + options + note), `quickAddNeedsSheet` (sheet only for 2+ sizes or a required option group), `estimateQuickTotal`, cash-given chips / change, `posHomePath`.
- [DECISION] The total on the Cash / UPI buttons is worked out on the device. `estimateQuickTotal` is the counter case of `billing/tax_engine.compute_bill` (no discounts, same state) in integer paise with ROUND_HALF_UP. Rates are in hundredths of a percent, so it can't drift. The server re-checks it (`expected_total` → 409 `total_changed` → the POS shows the real total and asks for a second tap). Unit tests use the backend's own numbers (`QuickSaleTaxTotalsTests`).
- [DECISION] Offline: `lib/pos/quickSale.ts` tries online with `Idempotency-Key`, and on a network error queues `order.quick_sale` / `billing.settle` **without** `expected_total` / `expected_due`. A sale the cashier already took money for is never refused at replay for a price change. Both kinds are money jobs (`isMoneyJob`). A hold is never queued.
- [DECISION] Opening: `/pos` (and login, which now lands on `/pos`) goes to the device's last choice (`localStorage meelmate.pos.home`, set by Floor's **Quick bill** / Quick bill's **Floor**), else Quick bill when `tables.floor` is off. A role that can't bill always gets Floor. Unpaid bills show newest first on screen (the API sends oldest first).
- [CODE_FACT] F8 Cash · F9 UPI · F4 Print bill (`QUICK_KEYS`); `/` search, Enter adds the first match and clears the search. No ₹2,000 cash chip (RBI withdrew it in 2023).

Verification: web tsc + eslint clean, vitest 616 OK (`quickBill.test.ts` 30 new). Local (`democafe`, `e2e_cash`): 2 × Tender coconut + 1 Large Lime soda = ₹163 (₹7.76 GST), ₹200 given → Return ₹37 → Cash → bill 2627-0058 · Token 1. "tender" Enter F4 → pre-bill, Token 2 in Unpaid bills → UPI → 2627-0059 TAX INVOICE (no DUPLICATE). Phone 375 px: dock with count · total · Cash · UPI, no sideways scroll, no console errors.

## 2026-10-24 — Full screen button (POS and KDS)

Asked: an option to make the POS full screen and leave it again. Contract `pwa.md` § 9.

- [CODE_FACT] `lib/ui/useFullscreen.ts` (Fullscreen API on `document.documentElement`, `webkit` fallback, never throws) + `components/FullscreenButton.tsx` in the top bars of `/pos/floor`, `/pos/counter`, `/pos/ticket/<id>` (`hide-phone`) and `/kds/board`. The label follows `fullscreenchange`, so Esc or the browser's own exit switch it back.
- [CODE_FACT] Next client-side navigation keeps the same document, so full screen survives Floor → ticket → Quick bill. A full reload leaves it. Browsers only enter on a tap.
- [WORKAROUND] The Claude desktop browser pane accepts `requestFullscreen()` but never settles it, so check full screen in Playwright Chromium (or real Chrome), not in the pane.
- [DECISION] No `title` on the button: some a11y tools read the title as its name instead of the visible "Full screen".

Verification: web tsc + eslint clean; vitest `fullscreenButton.test.ts` 5 new. Playwright Chromium on local `democafe`: floor enter → "Exit full screen", stays full screen on Quick bill and a ticket, `document.exitFullscreen()` → label back, button exit works, KDS board enters; 375 px Floor / Quick bill no sideways scroll, ticket button hidden; no page errors.

## 2026-10-24 — Quick bill: receipt-preview panel, no second print, Takeaway, add items

Asked (Mazak): printing the bill is as important as Cash / UPI, so don't make it small; show
3 bill-screen designs (`docs/v2/design/quick-bill-designs.html`; the user picked **B, Receipt
preview**); "print bill, then no print on cash"; bigger, squarer item cards that use a big
screen; add items after the bill was printed. A Takeaway switch was handed over from another
session (same screen). Contracts: `quick-bill.md` ("Bill panel = receipt preview", "Cart",
§ Second print after a pre-bill, § Add items to a printed bill), `receipt.md`, `shop-profile.md`,
`print-jobs.md`, `audit.md`, `pos.md`.

- [DECISION] Bill panel = the slip (`components/pos/QuickReceipt.tsx`): shop name · token / order type / time · rows with − qty + · packing / GST / round off · TOTAL, No paper switch on it: paper width (58 / 80 mm) is chosen by superadmin / support, not the shop (user, 2026-10-24); today it lives in the print app's `paper:` config, not on the server. **Print bill · Cash · UPI are three equal tiles**; Card · Cash given… · Open as ticket below. Cash given is folded behind "Cash given…".
- [DECISION] After Print bill the panel shows that bill as printed (dimmed slip, PRINTED · NOT PAID stamp) and the tiles become Reprint · Cash · UPI, which **settle that bill** (`settle()` now takes the bill from the panel too). Esc or a menu tap starts the next bill; the printed one stays in Unpaid bills. Print-then-collect is F4 → F8 instead of F4 → find it in Unpaid bills → Cash.
- [DECISION] Second print is a **shop setting**, `Tenant.print_bill_after_pre_bill` (default true = as before). Off: closing a bill whose pre-bill has the **same total** sends no BILL job; the original is still unissued, so the receipt page's first Print issues it. Pre-bill marker `Invoice.pre_bill_printed_at` / `pre_bill_total` is set by the quick-bill pre-bill job and by `POST …/receipt/print/` on an open bill (the receipt page now calls it before `window.print()`). `close` / `settle` return `meta.bill_print_skipped`; the Last bill strip then says "Not printed again". Kept on by default: the pre-bill says NOT A TAX INVOICE, so a GST shop opts in.
- [CODE_FACT] `lib/pos/api.ts` `apiWithMeta` returns the envelope `meta`; `quickSale.ts` `Sent<T>` carries it (settle's `bill_print_skipped`).
- [DECISION] Eat here / Takeaway is always on the bill (F2), not only when packing is charged. Takeaway = `is_parcel: true` + `table_label: "Takeaway"` (KOT, KDS, Unpaid bills say it); packing only when the shop charges it. Back to Eat here after every sale so dine-in is never charged packing. Floor's New takeaway opens `/pos/counter?takeaway=1` for roles that can bill.
- [DECISION] Add items to a printed bill goes on the **same** bill (`POST /orders/<id>/quick-add/`): kitchen gets only the new items, the bill is recalculated, an updated pre-bill prints (or, with Cash / UPI straight away, `print_pre_bill: false` then settle). Removing items stays on the ticket (**Fix on ticket**: discard the unpaid bill, fix, bill again) — no PIN needed there because an open bill has no number yet. The add mode reads the bill's rows from `GET /billing/invoices/<id>/`, so it works for an old bill from Unpaid bills too; the new total is the bill's total + the device's estimate of what the items add.
- [DECISION] Quick bill uses the full screen width (was capped at 1440 px) and its tiles are near-square, sized with the screen: columns `minmax(clamp(9rem, 8rem + 5vw, 14rem), 1fr)`, rows `minmax(clamp(7.5rem, 6.5rem + 4.2vw, 12rem), auto)`, photo on top.
- [DECISION] Phones (≤ 600 px): the Quick bill menu is a plain list (name left, price right, no photos, qty badge at the row start) — asked: "mobile: no image, just item list". 601–860 px keeps 2-column tiles.
- [WORKAROUND] `aspect-ratio` on the grid tiles made Chrome size the rows shorter than the tiles (rows overlapped and hid the prices); fixed row heights with `grid-auto-rows` instead.
- [WORKAROUND] The slip's clock is rendered only after mount (`mounted` flag): server and device times differ → hydration mismatch.
- [CODE_FACT] `quick-add` locks the order's open bills **before** the order (close / discard lock the bill first; the other order would deadlock). `send_to_kitchen(line_ids=…)` fires only the new lines. No `client_uuid`: only the `Idempotency-Key` stops a retry adding twice, so the POS sends one per attempt (the cart's `saleKey`).

Verification: backend 841 tests OK (pre-bill print 20 new, quick-add 15 new), `makemigrations --check` clean; web tsc + eslint clean, vitest 622 OK. Local (`democafe`, `e2e_cash`): 2 × Tender coconut → F4 → "Token 3 · waiting for payment" panel → F8 → 2627-0060 paid (`meta.bill_print_skipped: false`, setting on). F2 Takeaway → Print bill → Token 4 shows "Takeaway" in Unpaid bills → pay sheet **+ Add items** → +1 → F4 → bill ₹53 → ₹105, Unpaid bills ₹105 → **+ Add items** +1 → F8 → "Token 4 · Takeaway paid · ₹158.00 Cash" (2627-0061). 1920 px: 5 square tiles across; 375 px: plain list, no sideways scroll; no console errors.


## 2026-10-24 — Superadmin: shop status audit + safe delete

Asked: can superadmin delete or suspend a shop? Suspend existed (Status on the shop page), delete didn't, and status changes weren't audited. Then: "add the safe delete and audit log for status changes". Contracts: `ops-admin.md` § Delete a shop, `audit.md`.

- [DECISION] Delete only when: no platform staff login (`is_superuser`) belongs to the shop, no GST document was ever issued (closed bill, credit note, or a used document number), and the shop is already `suspended`. Suspending first means nobody can bill while it is deleted, and the suspend is itself audited. The shop code is typed to confirm. A shop with bills can only be suspended.
- [CODE_FACT] `Tenant.delete()` alone fails on PROTECT links (e.g. `MenuItem.category`, `OrderLine.menu_item`). `apps/core/shop_delete.py` `delete_order()` builds the order from the model graph: every model with a CASCADE FK to Tenant, sorted so a model that PROTECTs X goes before X and before every model that cascades into X. New tenant models need no change there.
- [CODE_FACT] `select_for_update()` together with `select_related("plan")` fails on Postgres ("FOR UPDATE cannot be applied to the nullable side of an outer join"). Lock the tenant row on its own.
- [CODE_FACT] AuditLog rows of a deleted shop stay, with `tenant = NULL`. The `tenant.delete` row has no tenant; `object_id` = the old tenant id.
- [WORKAROUND] Local browser check: `127.0.0.1:8000` is another project's runserver; `localhost:8000` (IPv6 `::1`) reaches the Docker API. Added `.claude/launch.json` `web-dev-3001` (CORS already allows :3001).

Verification: backend `apps.core.tests.test_ops_shop_delete` 8 new; `apps.core` + `apps.audit` 218 OK. Web tsc (own files) + eslint clean. Local superadmin on :3001 with a throwaway shop `zz-delete-check`: "Suspend first" note, button off → set suspended (audit row `trial → suspended` with the ops user) → wrong code blocked in the dialog → right code → DELETE 500, because the parallel paper-width session's `printjobs 0009_printagent_paper_mm` isn't applied to the dev DB yet. The transaction rolled back (shop intact, no `tenant.delete` row) and the error shows in the panel. `democafe` (closed bills): GST note, button off. Not seen in the browser: a successful delete + redirect (covered by the backend test).

## 2026-10-24 — Paper width (58 / 80 mm) is chosen by superadmin

Asked: "printer 80 mm and 58 mm is chosen by superadmin, not shop". Contracts: `print-jobs.md`
§ Paper width, `print-agent.md` § Paper from superadmin, `receipt.md`.

- [DECISION] `PrintAgent.paper_mm` (58 | 80 | null = the app's `paper:` config), set per printer in Superadmin → shop → Printers, for any app version. Print app **0.8.0** takes it from the heartbeat response (wins over config; an explicit `cols:` still wins for columns) and reports `meta.paper_mm`; older apps keep their config until updated.
- [DECISION] Shop fallback `Tenant.receipt_paper_mm` (58 | 80, default 80) for bills printed from the browser when no print app holds Bills. Receipt `paper_mm` = Bills printer's `paper_mm` → its reported paper → the shop fallback. The receipt page's per-device 58 / 80 toggle (`meelmate.receipt.paper`) and the Quick bill preview switch are gone.
- [DECISION] `PUT …/printer-map/` without `printers` saves only the shop settings (`receipt_paper_mm`, `print_job_timeout_seconds`; audited `settings_only: true`): a shop with no print app must not be switched to managed routing (and bill / KOT printing off) just to set its paper.
- [CODE_FACT] `printjobs.services.bill_paper_mm` adds one query to `build_receipt` whatever the printer count; BILL job payloads carry `paper_mm` too (agents ignore it).
- [WORKAROUND] Agent log line is ASCII (`paper -> 80mm (from Superadmin), 48 cols`): an arrow can't be written to a cp1252 Windows console and could kill the loop.
- [CODE_FACT] Not covered: the credit-note slip keeps its own per-device 58 / 80 toggle (`meelmate.creditNote.paper`); its payload has no `paper_mm`.

Verification: backend 725 (printjobs, billing, core, orders, fiscal) OK, `makemigrations --check` clean; print agent 171 OK; web tsc + eslint clean, vitest 630 OK. Print app 0.8.0 still has to be built and shipped (`build.sh` not run).

## 2026-10-24 — Quick bill menu list for shops without photos

Asked (seen on a live shop with no photos: tall cards with an empty photo space): "image optional;
if no image give listing, three options". Options in `docs/v2/design/quick-bill-no-photo-tiles.html`
(A compact cards · B menu list · C colour badges); the user picked **B**, for every shop.
Contract: `quick-bill.md` "Layout".

- [DECISION] Menu list when fewer than half of the shop's items have a photo (`prefersMenuList`); else the photo cards. The rule is per menu, not per category, so the look doesn't jump when the cashier changes category.
- [DECISION] Rows: qty badge · name · price (".00" dropped by `compactPriceText`) with a SIZES / OPTIONS tag; CSS columns `17rem 3`; **All** without a search is grouped under the category names in chip order (`groupMenuRows`, "Other" last), a category or a search shows only the rows. Cards and rows share one press handler (`itemPress`: tap +1, hold / right-click → sheet).
- [WORKAROUND] Two `next dev` servers in the same `web/` folder (ports 3000 and 3001, other sessions) share `.next` and the older one starts serving 404 for its chunks; check in the newer one (or stop one) instead of debugging the page.

Verification: web tsc + eslint clean, vitest 633 OK (`quickBill.test.ts` 3 new). Local `democafe` with photos hidden in the browser (patched `/catalog/items/`): 18 rows in 3 columns under Breakfast · Starters · Mains · Rice & meals · Beverages · Desserts, SIZES tags, tap → qty badge + slip row, Beverages → rows without headings; 375 px → 1 column, 54 px rows, no sideways scroll.

## 2026-10-24 — Quick bill: taller bill panel, Unpaid bills in the top bar

Asked (live screen): a bill showed only 2 items and hid the total; "suggest, give 3 designs".
Options in `docs/v2/design/quick-bill-taller-bill.html` (A slim panel · B slim + Unpaid bills in the
top bar · C pay bar across the bottom; measured on a 1440 × 740 mock with a 12-item bill: today 4,
A 6, B 8, C 8). The user picked **B**. Contract: `quick-bill.md` "Slim panel", § Unpaid bills.

- [DECISION] One header row (Bill · N items · small Eat here | Takeaway switch · Clear), one-line shop name, rows in the plain font, 30 px steppers, 76 px tiles. Desktop: only `.qr-slip__rows` scrolls; GST / TOTAL (`.qr-slip__totals`) stay in view. Phones keep page scroll.
- [DECISION] Unpaid bills became `UnpaidBillsMenu`: a top-bar button "Unpaid N · ₹total ▾" (orange, hidden when none) with the list in a popover; the row above the menu and bill is gone (~90 px back for both). Tap a bill → the same pay sheet.
- [CODE_FACT] The popover closes on Esc from a **document** keydown listener with `preventDefault`, which runs before the page's window-level shortcuts, so Esc never also clears a printed bill / add mode.
- [WORKAROUND] No Prettier config in `web/`: running `npx prettier` rewraps to 80 columns and churns lines; format by hand in the project style.

Verification: web tsc + eslint clean, vitest 633 OK. Local (`democafe`, 1440 × 740, port 3001): 11 rows in the bill → 5 rows visible + GST / Round off / TOTAL pinned (demo names carry the size, so many rows are 2 lines); Unpaid ▾ lists 9 bills in view, Esc closes it with the bill untouched, a bill opens its pay sheet; 375 px: full-width Unpaid button, one-row header, page scroll, no sideways scroll.

## 2026-10-24 — Date range picker for Bills (quick ranges + custom)

Asked: "instead of the default calendar picker, something with more UI / UX: custom range instead
of From / To, and Today, Yesterday, last week, month …". Contract: `billing.md` § Bill history "UI".

- [DECISION] One **Dates** button with quick ranges (All dates, Today, Yesterday, This week, Last week, Last 7 days, This month, Last month, Last 30 days) that apply at once, and a two-month calendar for a custom range (first day, last day, Apply). Phones: bottom sheet, chips, one month. Future days disabled; weeks start Monday; the device's calendar day (the counter is in the shop).
- [CODE_FACT] `lib/dateRange.ts` is pure (presets, labels like "12–16 Oct 2026", Monday-first month grid) with `tests/unit/dateRange.test.ts`; `components/DateRangePicker.tsx` + `styles/date-range.css` are reusable — the pop-up is a light card on both the dark POS and the light Admin, the trigger follows the bills field tokens. Next candidates: Admin reports, day close, audit, waste, purchase orders, reservations (17 browser date boxes left).

Verification: web tsc + eslint clean, `dateRange.test.ts` 6 OK. Local `/pos/bills` (port 3001): 9 quick ranges, September + October shown, today ringed, 7 future days disabled, 12 → 16 + Apply → "12–16 Oct 2026", "This week" → applies at once; 375 px → bottom sheet, chips, one month, no sideways scroll. (The list itself returned 500 while the backend agent's `paid_bill_print` migration was in progress.)

## 2026-10-24 — Counter ticket: hide table / kitchen controls

Asked (screenshots of Mazak's ticket after Quick bill → Open as ticket): "for a small shop, why is it
showing open as ticket — are these needed?" Contract: `pos.md` § Counter ticket.

- [DECISION] Keep **Open as ticket**: it is still the only way from Quick bill to a discount, buyer GSTIN or a part payment (`quick-bill.md` "Not in this slice"). Instead, the ticket hides what a counter shop can't use:
  - Without tables: line check boxes, Bill selected / seat, Move / merge, the waiter, and "Status: Open".
  - Without a kitchen: Send kitchen and the "pending" status.
  - "Bill all unbilled" becomes **Bill**, and the back button goes to Quick bill.
- [CODE_FACT] `usePosShopShape()` reuses the print-gate cache (`/tenant/me/` + `/print-jobs/settings/`, 5 min), so the ticket makes no extra request. `kitchen = print_kot_on_send || orders.kds`, the same as the server's `kitchen_in_use`. While unknown, the full ticket shows (fail open).
- [CODE_FACT] `TicketLineRow` takes `showCheck` / `showStatus`. Its meta line is now built from parts, so a hidden status leaves no leading " · ".

Verification: web tsc + eslint clean, vitest 641 OK (2 new shop-shape tests in `printStatus.test.ts`).
- Local `democafe` (port 3001), unchanged: the full ticket shows (Send kitchen, Bill selected, Move / merge).
- Same ticket with `/tenant/me/` features stripped of `tables.floor` + `orders.kds` and KOT printing off (fetch patched in the browser tab):
  - Shows only the lines with qty / note / discount / void, Subtotal, Cash / UPI / Card, **Bill F4**, Cancel ticket, and "Back to Quick bill".
  - Bill → open bill with Discount / Service, Customer GST details, Add cash pay, Pay due · close. Discarded afterwards.

## 2026-10-24 — "Print only when asked": three-way paid-bill printing + print on request

Asked: with "Print the bill again when paid" off, a direct Cash still printed. By design (the switch
only skips a **second** slip), so the user chose a third mode. Contract: `quick-bill.md` § Printing
when a bill is paid (+ billing.md, shop-profile.md, audit.md, print-jobs.md, receipt.md).

- [DECISION] `Tenant.paid_bill_print`: `always` (default) · `skip_after_pre_bill` (old switch off) · `on_request` (paying never prints; Print bill · pay later and Print pre-bill still do). Data migration core 0027 maps the old bool; the bool column stays, unused, for a rolling deploy and is out of the API. Admin → Shop profile → Bill printing: three radio cards.
- [DECISION] `POST /billing/invoices/<id>/print/` sends the bill to the **print app**: open → pre-bill; closed → the ORIGINAL once (409 `already_printed` after it was issued or while an original job still waits; 409 `no_bill_printer` when no print app would take it). Quick bill: the Last bill strip of a skipped print says "No slip printed — tap Print…" and Print calls it, falling back to the receipt page; the printed-bill **Reprint** sends the pre-bill the same way. Quick sale `pay` now returns `meta.bill_print_skipped`.
- [CODE_FACT] The original on request is claimed under the invoice row lock and counts queued agent originals (stale ones are failed first by the shop timeout), so two taps or a tap racing the browser claim never issue two originals (TransactionTestCase races in `test_paid_bill_print.py`).

Verification: backend 885 OK (`test_paid_bill_print.py` 34, replaces `test_pre_bill_print.py`), `makemigrations --check` clean; web tsc + eslint clean, vitest OK. Local (`democafe`, port 3001): Admin shows the three choices → "Print only when asked" saved → Quick bill Tender coconut → Cash → "Paid · ₹53.00 Cash · 2627-0063 · Token 7 · No slip printed — tap Print…" → Print → 409 `no_bill_printer` (no print app here) → receipt page with "Print / Save PDF" (ORIGINAL, not DUPLICATE); setting restored to "always".

## 2026-10-24 — Quick wins 1–4: date pickers everywhere, Bills totals + Paid by, search as you type, late unpaid bills

Picked from the "more value" list (items 1, 2, 3, 4). Contracts: `billing.md` § Bill history
(`method`, `totals=1`, "UI"), `quick-bill.md` § Unpaid bills (late).

- [DECISION] (1) Range picker on Admin Reports (no "All dates"; replaces From / To and its Today / Yesterday / Last 7 days / This month buttons), Day close, Audit. New **single-day** `DatePicker` (same file, shared calendar / pop-up pieces): Waste (past only), Reservations (future allowed; Today / Yesterday / Tomorrow), Purchase order expected date (future allowed, "No date" for the optional field). `.field .field-label` styles a caption that isn't a `<label>`.
- [DECISION] (2) Bills list `method=cash|upi|card` (bills with a payment by that method; split bills show their other methods too) and `totals=1` → `meta.totals { count, total, paid { cash, upi, card, other } }` over every matching bill. UI: **Paid by** chips and a totals bar ("65 bills · ₹14,694.56 · Cash … · UPI …"; ₹0 methods hidden). `BillHistory` takes an optional `apiMeta` (POS `apiWithMeta`, Admin `apiEnvelope`) for the first page; an older API → no bar.
- [DECISION] (3) Bills search as you type, 300 ms after the last key; Enter / Search still search at once. The debounce effect compares with the last searched text (a `useRef`), so React Strict Mode's double mount doesn't load twice.
- [DECISION] (4) An unpaid bill is **late** after 30 min (`LATE_AFTER_MS`, `isLateBill`): red row in the Unpaid ▾ list, "· N late" on the button (stronger orange).

Verification: web tsc + eslint clean, vitest (dateRange 7, billTotals 3 new, quickBill late 1). Local (`democafe`, port 3001): Reports "Today" → Last 7 days → 18–24 Oct report; Day close / Audit "All dates"; Waste Today / Yesterday, 7 future days off; Reservations Tomorrow, next month open; PO "No date" → 30 Oct 2026. POS Bills: totals "65 bills · ₹14,694.56 · Cash ₹13,629.56 · UPI ₹1,065.00", UPI → 5 bills (a split shows Cash ₹180), + Today → 1 bill ₹53; typing "0063" → after the pause 1 row (2627-0063). Quick bill: Unpaid 9 · 9 late (all old test bills red); a new Token 8 "now" not late.


## 2026-10-24 — Compact bill for the quick bill (only the legal lines)

Asked (Mazak photo: a 3-item pre-bill ran 40 lines): keep only the mandatory lines, quick bill first,
other bills later. Agreed slip in chat, then "remove reverse charge". Contract: `receipt.md`
§ Compact bill (+ print-agent.md, CORE.md).

- [DECISION] `Order.is_quick_bill` (migration `orders.0014`, `db_default=false`), set only by the quick sale's `create_order`; its bills get receipt `layout: "compact"`. Table / ticket bills stay `"full"`. A marker on the order (not the shop) so the same shop's table bills keep the full layout until the user moves them too.
- [DECISION] Dropped on compact: State line, table, intra-state place of supply, SAC on B2C bills (not needed below ₹5 Cr turnover; kept with a buyer GSTIN), item heading (58 mm), `1 x` rows, Subtotal without adjustments, the tax table + Total GST (now `CGST 2.5%` / `SGST 2.5%` rows under Taxable value), amount in words, Balance due on an unpaid pre-bill, the inclusive legend, reverse charge (user's call; always "No" for B2C), the default "Thank you — visit again". FSSAI moves up under the GSTIN.
- [DECISION] Kept because the law needs it: GSTIN, FSSAI (FSSAI order, bills since Oct 2021), bill number + date, taxable value, CGST / SGST rate + amount, the composition legend. GSTIN / FSSAI print only when set (Mazak has neither yet: the photo shows GST charged without a GSTIN — told the user).
- [CODE_FACT] The server blanks words / place of supply / inclusive legend / default footer for compact, so a print app older than 0.9.0 already prints shorter; agent 0.9.0 (`render.build_bill`, `_compact_tax_rows`) and `ReceiptView` print the real layout. `reverse_charge`, `fssai_line`, `table_label`, `supplier.state_*` stay in the payload for older renderers.
- [WORKAROUND] Browser check of `/pos/receipt/<id>` on a third dev port (3002) fails CORS (extra origins live in `local_settings.py`); covered by DOM tests (`tests/unit/compactReceipt.test.ts`). Dev DB keeps a suspended `compactdemo` shop (has closed bills, so it can't be deleted).

Verification: backend `apps.billing.tests.test_compact_receipt` 5 new + quick sale / quick add 54 OK, `makemigrations --check` clean; print agent 184 OK (`CompactBillTests` 13 new, fixtures `bill_compact_prebill` / `bill_compact` from `build_receipt`, version 0.9.0); web tsc + eslint clean, vitest receipt suites 104 OK (5 new).

## 2026-10-24 — Biometric attendance: eSSL / ZKTeco push devices (pilot eSSL X2008)

Asked: integrate the client's eSSL device with MeelMate's own global / device settings instead of
copying csap-erp's eSSL-only setup; punch rule "one punch opens the shift, the next closes it".
Contract: `biometric.md` (rewritten). Caddy: `deploy/iclock.caddy`, OPS.md §3.

- [DECISION] Vendor-neutral core + one driver per device family (`apps/biometric/drivers/`); first driver `zk_adms` (the device pushes to `/iclock/*`). Settings in three layers: `DeviceProfile` (global; protocol knobs are data — handshake lines, command templates, timings) ← `AttendanceDevice.overrides`; business rules per shop in `AttendanceSettings`. A firmware quirk is a profile edit, not a deploy.
- [DECISION] Toggle rule, double tap 120 s, max shift 16 h (an older open shift is closed at its own start with "Auto-closed: no clock-out punch"), punches before the claim are `history`, a punch older than the person's last punch or shift is `out_of_order` (history is never re-paired), > 10 min in the future is `rejected`.
- [DECISION] Device identity = serial number, unique across shops and stored upper-case; an unknown serial becomes a `pending` row (cap 200) and gets 403, so the device keeps its punches until a shop claims it. The real pilot serial stays out of the repo (it is the device's only credential); tests use a fake one.
- [DECISION] Fingerprint / face templates are never stored: template tables are acknowledged and dropped, template lines are redacted from the 7-day request log. Staff names go to the device only through `push_user`.
- [CODE_FACT] Pilot unit: eSSL X2008, platform ZMM200_TFT, firmware 8.0.4.2-20180713, Push Service 2.0.36-20180926.
- [CODE_FACT] On the droplet `api.meelmate.in` is served by the `*.meelmate.in` on-demand-TLS block, so plain HTTP to it is redirected. An explicit `http://api.meelmate.in` site serving only `/iclock/*` fixes that; checked with caddy:2.11.4 in Docker (server runs 2.11.4): `/iclock/*` proxied, other paths and hosts still 308 to HTTPS.
- [CODE_FACT] csap-erp lessons (`csap-erp/attendance/web.py`): the handshake text changed in several commits, serial not unique (cross-company mix-ups), numeric PINs, `OpStamp` never saved, an unacked command blocks the queue, punches only processed by a separate `sync_attendance` loop, templates stored and copied between devices, and an open `AllowAny` punch endpoint (flagged as its own task).
- [WORKAROUND] `select_for_update(of=("self",))` when locking an `AttendanceEvent`: a plain FOR UPDATE with the nullable device join fails on Postgres.
- [DECISION] Admin → **Attendance devices** (`/admin/attendance`, under Team, gated by `hr.biometric` in `planGates.ts`): devices with actions (send staff names, read users, restart, disable, remove) + setup card, staff device IDs with suggestions from the users each device reported, punches ("Needs linking" grouped by device ID → link replays them; "All recent"), rules. Shifts shows a "Fingerprint" badge. `DELETE devices/<id>/` answers with the envelope (`{id, released}`), not a bare 204, so the shared admin client reads it.
- [WORKAROUND] `manage.py test --parallel 4` over the whole suite dies with "cannot pickle 'traceback' object" (some test errors in a worker); the serial run is green and `apps.biometric` passes with `--parallel 3`. Run the full suite serially.

Verification: backend 936 OK (full suite, serial; 22 new in `apps.biometric.tests.test_biometric`), `makemigrations --check` clean; web tsc + eslint clean, vitest 674 (23 new `attendance.test.ts`), `next build` OK. Browser (dev `democafe`, `hr.biometric` switched on and back off): add / edit / disable / remove a device, a simulated device over `/iclock` (handshake, punches, user record), link an ID → punch replayed → Fingerprint badge on Shifts, 375 px. Caddy `iclock.caddy` validated and probed with caddy:2.11.4 in Docker.

## 2026-10-24 — Compact bill for table and ticket bills too

Asked right after the quick bill: "now do the same compact bill for table bills". Contract:
`receipt.md` § Compact bill (+ shop-profile.md, tax-profile.md, print-agent.md).

- [DECISION] **Every** bill is `layout: "compact"` (table, Floor takeaway, split / merged bills, reprints): one ticket flow, one layout. `Order.is_quick_bill` stays as the order's origin but no longer picks the layout.
- [DECISION] Table bills keep the table (the waiter matches each slip to its table): new payload `at_table` (= the linked order has a table) → `Table: T4  24-10-2026 09:25 PM` on one row, no order number; a table name too long for the row gets its own line, then `Date:`. Counter / takeaway orders print no table row. 58 mm table pre-bill: 17 lines.
- [DECISION] Server-side for all bills now: `amount_in_words` always "", no "Prices are inclusive of GST" legend, no default "Thank you — visit again" footer. Shop profile's footer field says "Optional. Leave it empty and the bill ends at the total." (placeholder "e.g. Thank you — visit again").
- [CODE_FACT] Agent stays 0.9.0 (not released yet); renderers keep the full layout only for payloads without `layout` (older servers).

Verification: backend full suite 937 OK (compact receipt 6 with table + Floor takeaway cases; GST / inclusive / line-discount asserts updated), `makemigrations --check` clean; print agent 188 OK (fixtures `bill_compact_table_prebill` / `bill_compact_table` from `build_receipt` with the seeded T4); web tsc + eslint clean, vitest 675 OK (compactReceipt 6). Not checked in a browser (third dev port blocked by CORS, as before).

## 2026-10-25 — Quick bill short codes + top sellers, better reports, profit per item

Picked from the "more value" list: 5 (find items faster), 10 (better reports), 12 (profit per
item). The user chose **size share of recipe** for costing sizes. Contracts: `quick-bill.md`
(Search order, § Short codes and top sellers), `reporting.md` (DayReport 2026-10-24 keys, § Item
profit, UI), `catalog.md`, `inventory.md`.

- [DECISION] Quick bill search order: short code exactly → first letters of consecutive words ("km" → Kanthari mandhi, "pam" → Peri peri alfaham mandhi) → a word starting with the text → name contains; top sellers first within a rank (`searchMenu`). Search looks through the whole menu, whatever chip is on.
- [DECISION] **★ Top sellers** chip (last 30 days, best first, max 24; `GET /catalog/items/top/`, cached for offline) is first, and Quick bill opens on it when it has ≥ 4 items. **All** and the categories keep the menu order, so positions don't jump from day to day.
- [DECISION] `MenuItem.short_code` (0–8 letters / digits, upper case, unique per shop when set; removing an item frees it). Admin → Menu item: Short code field with the duplicate error under it.
- [DECISION] Size costing = **`MenuItemVariant.recipe_share`** (default 1 = unchanged): Quarter 0.25 uses a quarter of the item's recipe — for profit **and** for stock deduction, restock and the oversell gate (selling a Quarter no longer needs a whole recipe in stock). Admin → Menu → Variants: Recipe share column + field.
- [DECISION] Reports → **Sales** tab: vs previous period tiles (sales, bills, average bill; arrow + signed % + "was …"), **Sales by hour** column chart (one series: no legend; ≤ 24 px columns, 4 px rounded tops, hover tooltip, busiest hour labelled, "Show as table"), **Best sellers** + **Slow items**. **Profit per item** tab: sales before GST − food cost (today's recipes and costs), sortable, "No recipe" / "Cost missing" flags with links to fix them, totals incl. "Sales not costed".
- [CODE_FACT] `_serialize_report` must string-ify every new money key: DRF turns a bare `Decimal` into a JSON number (the reporting test now checks `res.json()`, not just `res.data`).
- [WORKAROUND] Verify a web change against the Docker API (`:8000`) without disturbing other sessions' dev servers: a scratch `git worktree` with `web/node_modules` symlinked, own `.next`, temporary launch config on `:3001` (one of the two CORS-allowed ports), removed afterwards. Two `next dev` in the same `web/` share `.next` and break each other.

Verification: backend 988 OK (catalog short codes 20, recipe share 8, item profit 9, better reports 14 new), `makemigrations --check` clean (catalog 0011); web tsc + eslint clean, vitest 682 OK (quickBill search 3, reportsInsights 4 new). Local (`democafe`, isolated `:3001` → `:8000`): Quick bill opens on ★ Top sellers (7 items, Tender coconut first); "kf" → Kerala fish curry, "tc" → Tender coconut; Admin Dosa short code 7 → search "7" → Dosa; "7" on Idli sambar → "Another item already uses this code"; Dosa Plain share 0.5 → "× 0.5"; Reports Last 30 days: Sales ₹3,361.00 ▼ −70.5% (was ₹11,386.56), 15-hour chart with the ₹740 peak, Best sellers / Slow items; Profit tab: Tender coconut · One 41 × ₹25.00 cost → ₹855.00 profit 45.5%, totals 57.2% margin, 1 item not costed. Test data restored (code cleared, share 1).


## 2026-10-25 — Quick bill: discount + split pay on one screen

Asked: "instead of open ticket … do both in a single page". Design approved first
(`docs/v2/design/quick-bill-discount-split.html`: row Card · Split pay · Cash given… · Discount ·
More; business bill marked later, its address required — GST rule 46). Contracts: `quick-bill.md`
§ Discount and split pay, `manager-approval.md` (QuickSale binding).

- [DECISION] Quick sale takes `discount {type, value, reason}` (pay / bill only) and split `payments` (2–3 parts, each method once, every part but the **last** has an amount; the last takes the rest). Settle takes the same `payments` instead of `method`.
- [DECISION] "The last part takes the rest" (not "Σ parts = total"): an offline replay has no `expected_total`, so a price change lands on the UPI / card part and the typed cash stays what the drawer holds — the same rule as a one-method replay paying whatever is due.
- [DECISION] Discount approval is bound to the sale's `client_uuid` (`object_type` "QuickSale"): the bill doesn't exist when the manager types the PIN. `guard_and_audit_pricing(…, approval_object_id=)` runs **after** the `expected_total` check, so a 409 leaves the single-use token unused and "tap again" needs no second PIN.
- [DECISION] PIN at **Apply** (the manager is at the counter then); the token rides with the sale. Expired (120 s) or not matching → the server's 403 opens the PIN pad again and the sale retries once (`withManagerApproval`). A cart edit keeps the sale key (and the token) until a request went out with it (`saleKeySent`).
- [DECISION] A sale with a discount is never queued offline (an approval can't replay); split pay is queued like one-method pay. Discount sheet offline → "Discounts need a connection".
- [DECISION] Row fits the 370 px bill column at 0.82 rem with "10% off" (not "Discount 10%") once set; phones get a 3 + 2 grid. Open as ticket moved into **More** and asks first when a discount is set (not carried over).
- [CODE_FACT] `estimateQuickTotal` now sizes the bill discount like `services._compute_charge_amount` (percent of Σ line subtotals half-up, fixed capped) and allocates it with `allocatePaise` = `tax_engine.allocate` (floors, then largest remainder → larger weight → earlier line). Parity cases in `quickBill.test.ts` come from the server engine.
- [WORKAROUND] The browser tool's `type` action doesn't fire `keydown`, so the manager PIN pad (window keydown listener) ignores it; press digits with the `key` action ("4 8 2 9 1 5").
- [WORKAROUND] Two Next dev servers in the same `web/` share `.next`: after another session's server rebuilt, this session's tab loaded chunks with that server's `NEXT_PUBLIC_API_BASE` (`:8001`, blocked by CSP) and showed "Offline". Use the scratch-worktree setup from the 2026-10-25 entry above for long checks.

Verification: backend full suite 1008 OK (20 new in `apps.orders.tests.test_quick_sale_discount_split`: owner / cashier PIN / wrong-sale and too-small approvals, 409 keeps the token, print bill keeps the discount, split rest / replay / offline price change / 3 parts / validation, settle split after a part payment), `makemigrations --check` clean (no model change); web tsc + eslint clean, vitest 695 OK (discount parity cases from the server engine, split helpers). Browser (dev `democafe`, cashier `e2e_cash`, a temporary PIN on `e2e_mgr` removed afterwards): 2 × Tender coconut → 10% Regular customer → PIN pad → slip Subtotal ₹100 / Discount −₹10 / GST ₹4.50 / ₹95 → Split pay cash 50 + UPI 45 → 2627-0065 closed, 2 payments, `approved_discount` audited; 5% Staff meal, 2 min wait → Print bill → 403 → PIN pad again → printed slip with the discount → split cash 20 + Card 30; Unpaid → T5 → Split pay → cancel back to the pay sheet; More → Open as ticket asks first with a discount; Remove; 375 px: row 3 + 2, both sheets fit, no sideways scroll.

## 2026-10-25 — Open tickets only when something is open, name menu on Quick bill

Asked: build option A of `docs/v2/design/open-tickets-button.html`. Contract: `quick-bill.md`
§ Open tickets and the name menu.

- [DECISION] Shop without tables (`tables.floor` known off): **Open tickets N ▾** like Unpaid, gold, hidden at 0; counts active orders with **no bill yet** (no `order.invoice`, no non-void line on a bill), so a printed bill only shows in Unpaid. Rows: token · label, item count, age · who took it; late after 30 min. Shops with tables keep **Floor**. Filtered on the device from `GET /orders/?active=1` (8 s poll): no server change.
- [DECISION] Hiding the link cut a counter shop off from the Floor page's Clock in/out, Admin, Account and Sign out. User picked a **name menu** ("qbcash ▾", green dot on shift) over separate top-bar buttons or keeping a Floor link. Sign out + its outbox warning moved to `lib/pos/signOut.ts` / `SignOutWarning` and Floor uses them too.
- [CODE_FACT] `.topbar` has `backdrop-filter`, which makes it its own stacking layer at `z-index: auto`: positioned menu tiles later in the page painted over its drop-downs (the name menu's Sign out was unclickable). `.topbar` is now `position: relative; z-index: 30` (sheets are 40). On phones the name menu takes a full row and its list opens from the left.
- [WORKAROUND] Both CORS-allowed ports (3000 / 3001) were held by another session's dev servers, and the Docker API only answers those origins. Verified from a scratch worktree on `:3002` behind a tiny Node proxy on `:3003` (page and `/api/` on one origin, so no CORS; `NEXT_PUBLIC_API_BASE=http://localhost:3003/api/v1`), with temporary launch entries removed afterwards. `compactdemo` (the local counter shop) is suspended, so a throwaway counter shop `qbtest` (cashier `qbcash`, no usable password, token from the shell) was made for the check.

Verification: web tsc + eslint clean, vitest 702 OK (7 new in `openTickets.test.ts`: which orders count, titles / item counts, menu hidden at 0, count + late + pick, name menu clock in → Clock out, owner Admin, Sign out → logout + login). Browser (`qbtest`, 1400 px and 375 px): no Open tickets and no Floor at 0 → More → Open as ticket → back → "Open tickets 1 ▾" → list "Token 1 · Counter · 2 items · now · qbcash"; order backdated 40 min → red "· 1 late"; row → ticket → Bill → back: Open tickets gone, "Unpaid 1 ₹32.00"; name menu Clock in → "Clocked in" + dot → Clock out; Sign out → login (Quick bill and Floor). No backend change.

## 2026-10-25 — Remove items from a printed bill + shop switch for the manager PIN

Asked: "if a printed bill has a mistake, remove an item like add item" — then "build it with
manager approval, and a shop profile option for whether manager approval is needed, for all
manager things". Contracts: `quick-bill.md` § Remove items from a printed bill,
`manager-approval.md` § Shop setting, `shop-profile.md`.

- [DECISION] **− Remove items** next to **+ Add items** (printed-bill panel, Unpaid bills sheet) → `RemoveItemsSheet`: − / + per row (new quantity, 0 … bill qty, whole steps from a fraction), bin = all of it, `VOID_REASONS` + text, new total estimate. **Remove · print bill** (updated pre-bill) or **Remove only** ("Updated" stamp). Taking every row off is refused (`bill_would_be_empty`) with a link to the ticket to cancel the order.
- [DECISION] PIN for every removal by a cashier/waiter (not only fired rows): the risk is the printed bill the guest already holds (print, take cash, remove an item, keep the difference), and a counter shop with no kitchen never fires lines. Token bound to the bill + removed value Σ round2(qty × unit price) — before tax/discounts/packing so the POS computes the same figure exactly.
- [DECISION] One `POST /orders/<id>/quick-remove/` (one transaction, approval checked last so a 403 rolls everything back and a refused body never uses the token). A whole row: bill line deleted (open bill, no number yet), order line `void` + reason + no bill (counts in the day report's voids). Part of a row: both lines lowered, item adjustment re-sized.
- [DECISION] CANCEL KOT for removed rows the kitchen had, with the **removed** quantity (a copy of the order line with `quantity` = removed is passed to the KOT builder; routing still reads the real line). The ticket's partial qty decrease still prints none (Phase 3 item).
- [DECISION] Shop switch: `Tenant.manager_pin_required` (default on) + `manager_pin_skip` (actions that don't ask; stored, not the asked list, so a new action asks until a shop skips it; kept while the switch is off). Honoured in `consume_manager_approval`, so every protected endpoint follows it with no call-site change and the POS never opens the keypad (all flows try the call first). Admin → Shop profile → **Manager PIN**: switch + ticked list from `options.manager_pin_actions` (only the 9 enforced actions; `price_override`, `service_charge_remove`, `discard_invoice` are not switchable).
- [CODE_FACT] The browser tool's `type` action inserts text into the last focused field, not key events: on the counter it lands in the menu search behind the PIN pad. Use `key` ("9 9 9 0") to drive the keypad; real keyboards are fine (the pad listens to keydown in the capture phase).
- [WORKAROUND] Testing backend changes while another session edits the same tree: own `git worktree`, a second API container on `:8002` mounting the worktree's `backend/` with `DJANGO_DB_NAME` = a `pg_dump` copy of the dev DB (migrations applied there only), and `next dev` from the worktree on `:3001` pointed at it; a throwaway shop seeded by a `manage.py shell` script, sessions injected into `localStorage` (no passwords typed).

Verification: backend full suite 1038 OK (quick-remove 22 + manager PIN setting 8 new), `makemigrations --check` clean (core 0029); web tsc + eslint clean, vitest 707 OK (removeItems 12 new). Local (`ritest`, `:3001` → `:8002`): cashier removed 1 of 3 tea + the puff → PIN pad "2 items off (₹40.00)" → bill ₹116 → ₹74, CANCEL KOT (1 tea, 1 puff, "Wrong item"), updated pre-bill ₹74, audit approved by the owner; with "Remove items from a printed bill" unticked in Admin the next removal (Unpaid bills → − Remove items → Remove only) needed no PIN (₹74 → ₹32, "Updated" stamp); all-rows-off blocked; a 10% discounted bill ₹104 → ₹66 after one lime juice off, the panel keeps "Discount 10% · Regular customer" (the estimate passes the bill's discount to `estimateQuickTotal`); Esc in the sheet opened from Unpaid bills goes back to the pay sheet; phone width OK.

## 2026-10-25 — Manager PIN on the ticket (printed bills), switchable per shop

Asked after the remove-items slice: "yes add pin on ticket also, and all these pins can be required
for some restaurants, some not — controlled". The gap: on the ticket a cashier could discard a printed
bill and then void the (pending) items, or drop the service charge, with no PIN. Contracts:
`manager-approval.md` (Where it is enforced, Shop setting, Frontend), `billing.md`.

- [DECISION] PIN only for a **printed** bill (`Invoice.pre_bill_printed_at` — quick bill, quick add/remove, Print on request and the browser receipt print all set it): that is when the guest holds a total. A bill nobody has seen discards / changes freely, so a waiter fixing a mistaken Bill tap isn't slowed down.
- [DECISION] Discard of a printed bill → `Approval.DISCARD_INVOICE` (bound to the bill, checked after the discard so a 403 rolls it back; audit `printed`, `approved_by`). Lowering the service charge on one (off, lower value, or a type that charges less) → `Approval.SERVICE_CHARGE_REMOVE`; when the same pricing save also needs the discount PIN, that one token covers both (unless the shop skips the discount PIN).
- [DECISION] Both join `Approval.CONFIGURABLE` ("Throw away a printed bill", "Remove or lower the service charge") right after "Remove items from a printed bill", so Admin → Shop profile → Manager PIN lists 11 actions. Stored skip list → they ask in every shop until unticked.
- [DECISION] Ticket leave prompt: a **printed** bill now stays open ("Leave with a printed bill?" → Go to floor; pay from Unpaid bills / the table), like a part-paid one. Before, leaving always discarded an unpaid bill, which would now need a manager just to walk away.
- [CODE_FACT] `ManagerApprovalRequired(action=…)` → `error.details.action` (exception handler). `withManagerApproval` asks the keypad for that action when it differs from the call site's (`approvalForRetry`: same object binding, no amount) — the ticket's pricing save asks "discount" but may need "service_charge_remove".

Verification: backend full suite 1048 OK (printed-bill PINs 10 new), no migration; web tsc + eslint clean, vitest 716 OK (approvalForRetry 2 new). Local (`ritest`, `:3001` → `:8002`, cashier): Quick bill Print bill ₹58 → Unpaid bills → Open ticket → Discard bill opened the keypad "Discard a printed bill · The guest has this bill · ₹58.00"; Back to floor offered "Leave with a printed bill?" (stays open); service charge 10% added free (₹64), set to None → keypad switched to "Remove service charge", PIN → ₹58; Discard + PIN → "Open bill discarded"; audit rows actor = cashier, approved_by = owner, discard `printed: true`; settings list 11 actions.


## 2026-10-25 — CI: deploy-only on our runner, faster deploys, auto-rollback

Seen: the staging server was 7 commits behind. GitLab said "The Minhaj Sinan namespace has
reached its shared runner compute minutes quota". User: keep only deploying, the migration check
and checks for big server-down problems; cut the ~30 min. Contract / runbook:
`docs/v2/deploy/CI_CD.md`, `docs/v2/OPS.md` §4, `docs/v2/TESTING.md`.

- [CODE_FACT] Only `deploy_staging` ran on our droplet runner (tag `meelmate`); `web_lint`, `web_unit`, `backend_test` (and `open_mr_to_staging`) ran on GitLab shared runners, ~25 min per pipeline, on every v2/foundation push AND every staging merge. The deploy `needs:` those jobs, so once the 400 free minutes were gone no deploy ran (last: 2026-10-24 17:36 UTC, `3044d25`).
- [CODE_FACT] Droplet: 1 vCPU, 961 MB RAM (~200 MB free). Deploy jobs took 488–563 s; of the 17:28 one, the api image built in 13 s and the **web image in 6 min 17 s** (`docker history`). `NEXT_PUBLIC_BUILD_ID: ${SENTRY_RELEASE}` (the commit SHA) is a build arg, so the web image never came from cache, even for backend-only commits.
- [DECISION] `.gitlab-ci.yml` = one job (`deploy_staging`, staging only, our runner, `resource_group: staging`); v2/foundation pushes start no pipeline. The full gates run on the dev machine before every push (TESTING.md says so now). Turn off instance runners in GitLab settings (user, once).
- [DECISION] Deploy script: keeps the RUNNING api / web images as `*-rollback` (not the `:prod` tags — a deploy that stopped at migrate leaves `:prod` on its build); new **checks** in the new image before backup / migrate (`check --deploy --fail-level ERROR`, `makemigrations --check --dry-run`, `migrate --plan`); a failed `up` or smoke **rolls back by itself** (retag, `up -d`, wait for api + web, `failed=… rolled_back_to=…` in the deploy log, job fails); elapsed time on every step.
- [DECISION] Web build id = `w` + `git rev-parse --short=12 HEAD:web` (`WEB_BUILD_ID`), so unchanged `web/` → same build args → cached image. `SKIP_BUILD_CHECKS=1` makes `next build` skip its type check + lint on the droplet (`next.config.ts` `eslint.ignoreDuringBuilds` / `typescript.ignoreBuildErrors`); unset elsewhere. The service-worker version now changes only when web code changes.
- [WORKAROUND] The deploy script was exercised in a bash 5 container (`meelmate-api:latest`) with stand-in `git` / `docker` / `curl`: success, checks fail, migrate fail, `up` fail, new release never ready → nothing changed / old release serving / auto-rollback with the log line, as intended. `shellcheck` isn't installed (not downloaded).

Verification: `bash -n` OK; 5 simulated deploy scenarios as above; `docker compose config` with the example env passes `NEXT_PUBLIC_BUILD_ID` / `SKIP_BUILD_CHECKS` to the web build; `SKIP_BUILD_CHECKS=1 next build` in a scratch worktree: "Skipping validation of types / Skipping linting", build OK; web tsc + eslint clean. The first real run is the staging deploy of this commit.

## 2026-10-25 — Open orders screen: every open order with its items, bill in one tap

User asked for an open orders list with the items so a bill is one click (the Open tickets drop-down showed only "3 items" and billing went through the ticket). Choices: Quick bill's buttons on each card (Cash / UPI / Card = paid and closed, Print bill = pay later), all shops. Contract: `quick-bill.md` § Open orders screen.

- [DECISION] `GET /orders/open/` carries a server `bill_preview` per order instead of a device estimate: open tickets can have item discounts, packing and modifiers that `estimateQuickTotal` doesn't cover. `POST /orders/<id>/checkout/` still checks `expected_total` (409 `total_changed`) like the quick sale.
- [CODE_FACT] Bill pricing has one pure path now: `billing/pricing.price_bill` (via `legal.price_invoice`). `legal.apply_tax(invoice)` (every recalculation) and the preview both use it; `billing.services.new_invoice` / `new_invoice_line` build the unsaved bill both save or price; `orders.services.order_bill_fields` / `order_line_bill_fields` are the shared arguments of `create_invoice_from_order`. A default added in `new_invoice` shows in the preview too.
- [CODE_FACT] `resolve_tax_rate(shop_rate=…)` + `shop_tax_rate(tenant)`: the preview looks up the shop rate once for all lines; a loaded inactive tax profile is no longer re-queried (same answer, one query less per line).
- [CODE_FACT] Checkout fires only the lines not sent to the kitchen yet when the shop uses one (`kitchen_in_use`), then bills every non-void line; already closed / already on a bill → 409 `already_billed`.
- [DECISION] The counter shop's Open tickets drop-down (`OpenTickets.tsx`) is gone: **Open orders N** (gold, hidden at 0, "· N late") links to `/pos/open` from Quick bill (every shop) and the Floor. Counts come from `GET /orders/?active=1`; only the screen calls the heavier `/orders/open/`.
- [WORKAROUND] Local dev DB was missing `core.0029_tenant_manager_pin_setting` (every API call 500'd); `docker exec meelmate-api-1 python manage.py migrate` fixed it.

Verification: backend 1084 tests OK (36 new, `orders/tests/test_open_orders.py`), web tsc + eslint clean, vitest 737 passed, `next build` OK. Browser (democafe, local): Floor and Quick bill show Open orders; T2 Cash → "T2 paid · ₹777.00 cash" (preview = bill, no 409); T3 Print bill → in Unpaid bills at ₹567.00; phone width one column with Back / Refresh dock.

## 2026-10-25 — Print app: several printers per computer (agent 0.10.0, Mac drop 1)

Asked: one print app that drives any printer (USB, Bluetooth, WiFi, Ethernet) and any number of them in one shop; build it all on the Mac first, then Windows (`print-agent/windows/PLAN.md`, "Order of work").

- [DECISION] Each printer stays its own print app to MeelMate (own `agent_id`, heartbeat, poll, claim). Server, printer map, paper, copies and the POS pill need no change; one computer just reports 2–4 printers. The app runs one agent child per printer (`app_support.Fleet`), so a hung Bluetooth open stops only that printer.
- [DECISION] What a printer prints is set only in Superadmin → shop → Printers (user, 2026-10-25). The print apps show it read-only and follow the server from the next heartbeat. Superadmin → Printers becomes cards grouped by computer; shop Admin → Printer stays read-only and gets the Bill printing choice from Shop profile (web drop 4).
- [DECISION] Shared code moved to `print-agent/core/` (`meelmate_print/`, `tests/`, `requirements.txt`, `config.example.yaml`, `run_agent.py`); `macos/build.sh` and `windows/build.ps1` build from it instead of copying `macos/meelmate_print`.
- [CODE_FACT] `config.yaml` gains `printers:`; shared top-level keys are `api_base, tenant_slug, token, poll_seconds, heartbeat_seconds, printer_check_seconds, branch`, everything else is per printer and a stray top-level copy is ignored. A file without `printers:` is printer `main` everywhere; the Mac app moves it to `printers:` on its first 0.10.0 launch keeping the `agent_id` (ids keep `_`: `clean_agent_id`, not `slug`, or Superadmin would lose its ticks).
- [CODE_FACT] First printer added takes the computer's `agent_id` (the row Connect made), later ones `<computer>-<printer id>`; a printer keeps its `agent_id` when renamed, re-connected or paused. Same physical printer twice is refused by key (`usb:<vid>:<pid>`, `bt:<address>`, `net:<host>:<port>`).
- [CODE_FACT] Heartbeat `meta` adds `printer_id` and `computer`; per-printer `status/<id>.json` and `printer-<id>.log`. CLI: `--printer`, `--list-printers`, `--virtual-printer [HOST:]PORT --virtual-out DIR` (pretend LAN printer: ESC/POS back to text, `[QR …]`, `[OPEN DRAWER pin 2]`, `~~~` cuts).
- [WORKAROUND] Mac agent children exit with the app because they watch `getppid()` (`--app-name mac`); a test driver without that flag leaves orphans. Windows can't rely on `getppid()` (a dead parent's pid stays) → Job Object in the Windows plan.
- [CODE_FACT] Local throwaway shop `printlab` (seeded demo, printer map: Bills + drawer → `lab-mac`, KOT → `lab-mac-kitchen`, KOT section Bar (Beverages) → `lab-mac-bar`) is kept for Mac drop 2 testing.

Verification: print agent 217 tests OK (29 new, `tests/test_printers.py`). Local API end to end: three pretend printers in one config → one order printed the food KOT on the kitchen printer, the drink KOT ("No ice") on the bar printer, the 80 mm tax invoice and the drawer kick on the counter printer; all four jobs `printed` and claimed by the right `agent_id`. Mac app smoke run (test home, old one-printer config): moved to `printers:` with the same `agent_id`, printer online, heartbeat ok, child exited with the app.

## 2026-10-25 — Print app 0.11.0: menu per printer + Printers window (Mac drop 2)

- [DECISION] One Printers window for Mac and Windows: `meelmate_print/ui/printers.html` (plain HTML/JS, no build) in a WKWebView on the Mac (`mac_window.py`), pywebview on Windows later. Every action goes through `app_api.PrintersApi.call(method, params)` (tested without AppKit); the page opened in a plain browser runs on sample data for design review. Chosen over native AppKit dialogs (not reusable on Windows) and over a separate pywebview process on the Mac (pywebview wants the main run loop the menu-bar app already owns).
- [DECISION] What a printer prints stays Superadmin-only: the heartbeat response gains `prints` (Superadmin's words, `agent_prints_labels`, same rules as web `agentPrintsLabels`), the agent writes it to its status file, the app shows it read-only and follows a change at the next heartbeat (verified live: KOT moved kitchen → counter in the printer map, both cards changed with no restart). The cash drawer is not an app setting either (new printers ask for drawer kicks; Superadmin's tick routes them).
- [CODE_FACT] Test page on a running printer goes through its agent (`status/<id>.test` request file → printed on the open link → `last_test` in status): the app never stops an agent that holds a USB claim or a Bluetooth channel. New / paused printers use the `--test-page` helper (a new one with a temp one-printer config).
- [CODE_FACT] Finding printers runs in a helper child (`--discover usb|bluetooth|network`) so a libusb / IOBluetooth crash can't take the menu down. Network scan includes this computer (pretend printers) and takes ≈ 1.6 s for a /24.
- [CODE_FACT] Per printer `cut: full | partial | none` (`GS V 0 / 1` / feed only) and `feed_before_cut` 0–8; defaults keep the old bytes byte-for-byte (test).
- [WORKAROUND] PyInstaller `--collect-data meelmate_print` skips it ("not a package" when found through `--paths`); `build.sh` adds `--add-data core/meelmate_print/ui:meelmate_print/ui` and fails the build if `printers.html` is missing from the app.
- [CODE_FACT] The built app (and the installed 0.7.0) exits 0 at once when exec'd from a shell with no arguments; with `--app` or a Finder-style `-psn_…` it runs. Use `--app` when testing the built binary from Terminal; Finder and the login item are unaffected.
- [WORKAROUND] The desktop preview pane can't serve files from ~/Documents (macOS privacy: getcwd / reads denied for its server process); preview the window page from a copy in the session scratchpad.

Verification: print agent 243 tests OK (26 new `tests/test_app_api.py`); backend `test_heartbeat_prints` 3 OK. Window in the browser preview (demo): list, settings panel (paper "set by MeelMate"), Add printer USB → WiFi → pick → test page → "Did it print?" → name → saved card "Prints: Nothing yet", no console errors. Real Mac app (dev and built 0.11.0, test home, local API, printlab, three pretend printers): window opened and drew 3 printers through the WKWebView bridge; status files carried `prints` Bills + Cash drawer / KOT / KOT: Bar; a test-page request printed "MEELMATE / Kitchen printer / WIFI TEST OK" on the kitchen pretend printer.

## 2026-10-25 — Print app 1.0.0: Mac printer (CUPS) + first real upgrade (Mac drop 3)

- [CODE_FACT] `transport: cups` (Mac printer, a System Settings queue): `lp -o raw` from stdin, then wait for `lpstat` to show the job **completed**; a paused queue, a stopped job or 20 s without finishing cancels the job and fails the slip (CUPS accepts jobs for a printer that is off). `LC_ALL=C` so the English lpstat text parses on any Mac language. Tested with a fake lp / lpstat (no queue on the dev Mac; adding one changes system settings, so the real check is the user's).
- [CODE_FACT] Start at login is set once, on a successful Connect (`PrintersApi.on_connected`). 0.11.0 set it on every config sync, which re-enabled it after the user turned "Open at login" off.
- [CODE_FACT] Real upgrade on the user's Mac: 0.7.0 → 1.0.0 (Mazak shop on api.meelmate.in, Food Chow over Bluetooth rfcomm). The app moved `config.yaml` to `printers:` (id `main`, `agent_id: food-chow` kept), connected, read "Prints: Bills", and printed a test page through the running agent (170 bytes on RFCOMM channel 1); no new Bluetooth prompt. Backups: `config.yaml.bak-0.7.0` next to the config, the 0.7.0 app in the session scratchpad.
- [DECISION] No test bill on the Mazak shop: it would use up a real invoice number. Bills / KOTs were proven on the local `printlab` shop with pretend printers; two real printers splitting bills and KOTs is the next hardware check.

Verification: print agent 254 tests OK (10 new `tests/test_cups_transport.py`); `MeelMate-Print-1.0.0.dmg` built (tests + bundled preview + Printers window page check); installed and running on the user's Mac, test page printed ("printed", user).

## 2026-10-25 — Superadmin printer cards like the print app; Bill printing on Admin → Printer (web drop 4)

- [DECISION] Superadmin → shop → Printers keeps its logic (whole-map Save, moves, undo, polls that keep unsaved ticks) and changes the look to the approved mockup: printers grouped by computer (`meta.computer` from print app ≥ 1.0.0, "Older print apps" last, flat when nobody says), named as the shop named them in the app (`printerDisplayName`: `device_label` unless an old generic label), connection label incl. "Mac printer" / "Windows printer", amber dot when the app is live but its printer is not, ticks as chips. Only Superadmin sets what a printer prints (user, 2026-10-25); shop Admin → Printer stays read-only (now shows names too).
- [DECISION] "Bill printing" (`paid_bill_print`) moved from Shop profile to Admin → Printer (`BillPrintingPanel`, loads and PATCHes only that field, owner / manager edit, hidden when settings can't be read). It only decides whether paying sends the bill to the print app, so it belongs with the printers; the Printer page needs the Printers module, which switches on when a print app connects.
- [CODE_FACT] `PrinterTickBox` `variant="chip"` keeps the checkbox (keyboard / screen reader / the existing tests) and moves the hint + "Moved from" note into its description (sr-only) and tooltip; the card shows the moves once, below the chips (`aria-hidden`, so they are not read twice). Move notes now use the other printer's display name.
- [CODE_FACT] Admin → Shop profile is behind the `settings.shop_profile` plan feature (the local Small-shop trial `printlab` is sent to the dashboard); not related to this change.

Verification: web 743 tests (6 new: `printerCardHelpers`, `billPrintingPanel`, grouped cards in `opsShopPrinters`), tsc, eslint clean. Browser (local, printlab with three live pretend printers on print app 1.0.0): Superadmin group "Dev-Codesap · Mac · MeelMate Print 1.0.0 · 3 printers", cards Counter / Kitchen / Bar printer with their chips; ticking Bills on Kitchen showed "Bills: Moved from lab-mac" (now the printer's name) and "Nothing ticked" on Counter, not saved. Shop owner Admin → Printer: names, Prints lines, Bill printing with three choices.

## 2026-10-25 — Windows print app 1.1.0, written on the Mac, built by GitHub Actions

Asked: the Windows app, but not by cloning the whole project onto the Windows PC.

- [DECISION] Write the Windows code on the Mac (shared core + Windows-only modules tested with fake Win32), build it on GitHub Actions (`windows-latest`: shared tests on Windows → PyInstaller onedir → Inno Setup), download the installer artifact on the Windows PC. The Windows PC only installs and tests. GitHub, not GitLab: GitLab CI stays deploy-only (its shared minutes ran out before).
- [DECISION] Same window and logic as the Mac: `ui/printers.html` + `PrintersApi` through pywebview's `js_api` (page waits for `pywebviewready`, 1.5 s, else demo), tray from `menu_summary` (pystray). Threads: main = pywebview, tray = pystray, worker = Fleet + tray refresh; only the worker starts / stops agents.
- [CODE_FACT] USB on Windows goes through usbprint.sys (SetupAPI `GUID_DEVINTERFACE_USBPRINT` + CreateFile / WriteFile): nothing to install and the Windows printer queue keeps working, unlike libusb + Zadig. Same `usb: {vendor_id, product_id}` config as the Mac.
- [CODE_FACT] Bluetooth on Windows: the config stores the address; the COM port is looked up each time (Windows renumbers ports after re-pairing). Spooler printers: RAW (XPS_PASS fallback), wait until the job leaves the queue, delete it on error / timeout.
- [CODE_FACT] Windows agents can't watch `getppid()` (a dead parent's pid doesn't change), so they run in a Job Object with KILL_ON_JOB_CLOSE. pystray actions must take exactly (icon, item): default-argument lambdas break its arity check (`_cb` helper).
- [WORKAROUND] A windowed (no console) Windows exe may have `sys.stdout = None`: CLI JSON output uses `print` (a no-op then) instead of `sys.stdout.write`; the agent children get real stdout (the log file) from the Fleet.

Verification: print agent 276 tests on the Mac (22 new `tests/test_windows.py`: spooler wait / delete / XPS_PASS, usbprint chunks + 1284 names, Bluetooth COM lookup + registry names, Run key, Job popen, mutex, old task removal, tray menu arity). The Windows build itself is verified on the first GitHub Actions run, and the app on the Windows PC.

## 2026-10-27 — Biometric backend: ops API, attendance report + CSV, staff consent, device simulator

Asked: finish the biometric backend (contract written first: `biometric.md` § Staff consent,
§ Ops / superadmin API, § Test without a device; `staff-shifts.md` § Attendance report). Web screens
are a separate frontend slice.

- [DECISION] Attendance report `GET /shifts/report/` is pure computation in `apps/core/shift_report.py` over `StaffShift` (POS + fingerprint), owner/manager only (`forbidden` like `?mine=0`), ≤ 31 dates inclusive. A shift belongs to the shop-local date of its clock-in (night shift on day 1); open shift = present, 0 s, `open`; auto-closed shift = present, 0 s, `missed_out`, and `last_out` stays null when a day only has auto-closed clock-outs. Active staff always listed (absent = 0), inactive only with a shift. CSV `export=daily|summary`: UTF-8 BOM, role label, hours `7.50`, leading `= + - @` / tab / CR escaped with `'`, summary `Total` row.
- [CODE_FACT] `?format=` is reserved by DRF, so the report uses `export=`. With only `JSONRenderer` configured, a download sending `Accept: text/csv` would get 406 before the view runs: the report is an `APIView` with a content negotiation that always picks the JSON renderer, and returns a plain `HttpResponse` for CSV (errors stay JSON envelopes).
- [DECISION] `AUTO_CLOSE_NOTE` moved to `apps.core.shift_services` (biometric imports it) so core never imports the biometric app; detection is "note contains the auto-close line" because the rule appends it to an existing note.
- [DECISION] Staff consent: `StaffBiometricConsent` (tenant-scoped, 1:1 user, `withdrawn_at`); `PUT staff/<id>/` → `update_staff_biometric` in one transaction (staff row locked first so a double tap can't insert two rows): ID format → consent rule (`consent_required` / `validation_error`) → "taken"; a refused ID records no consent. `{device_user_id: "", consent: true}` records consent with no ID yet (row added to the contract). Punch processing never reads consent — staff linked before 2026-10-27 keep punching; "Record consent" = same ID + `consent: true`.
- [DECISION] Ops API `/api/v1/ops/biometric/` (mounted before the generic `api/v1/` include): device PATCH validates every field first, then applies under `select_for_update` (no `select_related` on the locked query — nullable joins can't be locked), reusing `claim_device` / `release_device`; another shop → 409 `release_first`; the platform tenant is "not a shop" (404). List counts (`pending_commands`, `punches_7d`) are correlated subqueries: two `Count()` joins in one query multiply each other. `feature_on` from one `PlanFeature` query for the whole list. Profiles: unticking the default is refused (make another the default), the default flip clears the old one in the same transaction (one-default-per-driver constraint). Ops commands only for an active device in a shop (400 otherwise).
- [DECISION] `driver.validate_settings(obj) -> list[str]` (generic rules in `drivers/base.py`, zk_adms `SETTINGS_RULES`): known top-level keys only, template maps with safe keys and ≤ 300-char values without CR/LF (tabs allowed: `push_user` needs them), int ranges (bool is not an int), ≤ 8 KB. Used by ops PATCH/POST and the Django admin forms (`DeviceProfileForm`, `AttendanceDeviceForm`). Consent admin is read-only, no add.
- [CODE_FACT] `manage.py biometric_simulate` (stdlib urllib): handshake → OPERLOG users → ATTLOG punches (`PIN⇥time⇥0⇥1⇥0`) → one poll, acks any `C:<id>:…` with `Return=0`. Default punch time = the handshake's `ServerTime` (shop-local), `--tz` only as fallback; stops after a refused handshake (unknown serial = new pending device); non-local hosts are a dry run unless `--yes`. Tests route urlopen into the Django test client.
- [WORKAROUND] The Bash tool runs zsh: `E="-e DJANGO_DB_NAME=x"; docker exec $E …` is NOT word-split, docker gets one malformed `-e` arg and the command runs on the default (dev) DB. Always write `docker exec -e DJANGO_DB_NAME=x …` literally. (It cost one reverse/forward of `biometric.0003` on the dev DB; the new consent table was empty — no consent audit rows existed — and nothing else was touched.)
- [CODE_FACT] Migration `biometric.0003_staffbiometricconsent` is one `CreateModel` (additive); `migrate biometric 0002` → table gone, forward again → table back, checked on a throwaway DB.

Verification: `TEST_DB=test_biometric_night scripts/ci/backend_checks.sh` all gates passed — makemigrations --check clean, check + check --deploy clean, full suite 1127 tests OK (40 new: `test_ops` 14, `test_consent` 11, `test_shift_report` 8, `test_simulate` 7; `test_staff_device_ids_are_unique_per_shop` now sends `consent: true`). Dev DB migrated forward to `biometric.0003`; live dev routes answer 401 anonymous; `ft-*` shops untouched.

## 2026-10-27 — Biometric web: Superadmin → Biometric, consent tick, attendance report; device live

- [DECISION] Superadmin → Biometric (`/superadmin/biometric`, nav under Hardware): Devices tab (pending "Waiting to be added" first, then In shops / Disabled; drawer to add to a shop / release / profile / overrides JSON with server field errors / commands / request log; delete only pending junk) and Profiles tab (default locked: make another the default first). Branch list comes from the existing `ops/tenants/<id>/printer-map/` (`branches`); there is no ops branch endpoint.
- [DECISION] Consent tick in Admin → Attendance devices → Staff device IDs ("… agreed to use their fingerprint …; MeelMate never gets it"), "Consent not recorded" chip + "Record consent" for staff linked before 2026-10-27, "Also withdraw consent" when clearing an ID; "Link to staff" in Punches asks for the tick too.
- [DECISION] Admin → Staff shifts has "Today" and "Attendance report" tabs (`?tab=report`); daily / summary CSV through `apiDownload()` (blob). `CORS_EXPOSE_HEADERS` only exposes `x-request-id`, so the browser builds the same filename itself.
- [CODE_FACT] `deploy/iclock.caddy` installed on the droplet by the user 2026-10-27 00:37 IST (backup `/etc/caddy/Caddyfile.bak-iclock`, undo in `OPS.md` §3). After the reload every other host still 308s HTTP → HTTPS; `http://api.meelmate.in/iclock/cdata` → `SN required [400]`.
- [CODE_FACT] The pilot eSSL X2008 now pushes to `api.meelmate.in` (port 80, every ~15 s) and is claimed by `bigdaycafe`; first real punch 01:03 IST (device ID 66). Live shop: never send test punches there — use `biometric_simulate` locally.

Verification: web 826 tests (83 new), tsc, eslint clean. Local browser run on a throwaway shop `biolab` (never `ft-*`): simulator serial → pending card in Superadmin → "Add to shop" → simulator users + punch → Admin shows the waiting punch → Save ID 7 without the tick refused ("Tick the box…"), with the tick → "1 waiting punch was applied. Consent recorded" → report 1–27 Oct: anu 6 days 53h 10m (5 × 10h 38m + open today), night shift biju 46h 15m, rafi 14h 40m, salim 1 missed clock-out; CSV daily / summary with UTF-8 BOM.

## 2026-10-27 — Attendance day view (report v2) + work hours (late / early / half day)

Asked after the first real punches at bigdaycafe: a csap-erp-style daily attendance table as the
main Attendance view, with numbers payroll can reuse. Contract: `staff-shifts.md` § Attendance day
view, `biometric.md` § Work hours. Web screens are the frontend slice; iclock / punch processing
untouched (bigdaycafe's device is live).

- [DECISION] Same endpoint `GET /shifts/report/`, now every date per staff with `status`: a day with shifts is `still_in` > `half_day` (rule set, no missed clock-out, worked < limit) > `present`; a day without is `not_joined` first, then `absent` / `not_in` / `upcoming` against the shop's today. Working = closed real shifts, Break = next in − previous real out (≥ 0), Total = last real out − first in (null while open / no real out). Punches list every in / out in time order (stable sort: an out and the next in at the same minute stay out-first); an auto-closed shift gives only its in; `next_day` marks an out after midnight. `?date=` = one day and wins over from / to.
- [DECISION] "Joined" = the earlier of `date_joined` and the person's first shift: punches replayed when a device ID is linked can predate the staff account, and those days must not be `not_joined` (found on the dev `biolab` data: absent days showed as not joined between worked days).
- [DECISION] Late / early in shop-local time vs `work_start` / `work_end` (person's own times, else the shop's): whole minutes rounded down, counted only above the grace (same grace both ways), expected end on the next day when end ≤ start. Owners are listed only with a shift in the range or a device ID.
- [DECISION] Rules live in `apps.biometric` (`AttendanceSettings` + new `StaffWorkHours`); `shift_report.load_rules` reads them with `django.apps.get_model` inside the function and `.filter().first()` (a GET never creates settings rows), and returns no rules while `hr.biometric` is off (the owner can't see or edit them then). Settings PATCH checks "both or neither, not equal" on the result of the PATCH.
- [WORKAROUND] Django drops the DB default after adding a NOT NULL column with `default=`; then code from before the migration can't insert rows (punch processing creates `AttendanceSettings` on a shop's first punch). `late_grace_minutes` uses `db_default=0` so the column keeps `DEFAULT 0`; checked with a raw old-style INSERT on the throwaway DB.
- [CODE_FACT] Migration `biometric.0004_work_hours`: 4 `AddField` (3 nullable, 1 with DB default) + `CreateModel StaffWorkHours` (1:1 user, check start ≠ end). Reverse to 0003 removes exactly those; forward again restores them (throwaway DB `migcheck_biometric_v2`, `-e DJANGO_DB_NAME` written literally and the target printed first).

Verification: `TEST_DB=test_biometric_v2 scripts/ci/backend_checks.sh` all gates passed — makemigrations --check clean, check + check --deploy clean, full suite 1140 tests OK (`test_shift_report` rewritten for v2: 16 tests; new `test_work_hours` 6; two older assertions updated to the new settings shape / owner rule). Dev DB forward-migrated to `biometric.0004`; read-only smoke on `biolab` (night shift, still in, missed out, breaks) created no settings rows; `ft-*` + `biolab` untouched; iclock views / drivers / punch processing unchanged.

## 2026-10-27 — Attendance table is the main Attendance view (web)

Asked 2026-10-27 (owner, after the first real punches at bigdaycafe): a csap-erp-style daily
attendance table instead of "device IDs + punches"; payroll later on the same numbers.

- [DECISION] Admin → Attendance (`/admin/attendance`, sidebar "Attendance") = tabs Day (default) · Summary · Devices & setup (`?tab=day|summary|setup`). Day: ‹ / › / Today / date picker, staff (+ branch when > 1) filter, daily CSV for that date, rows expand to every punch ("1:15 AM out · POS (next day)"), a day line "Present N · Half day N · Absent N · Still in N · Late N"; refreshes every 60 s only for today while visible. Summary: range (1st → today), per-staff Present / Half days / Absent / Late / Early / Working / Break / Missed outs + total, click → that person's day grid.
- [DECISION] Staff shifts → Attendance report shows the same Day / Summary components (shared `AttendanceTable`), for shops clocking in on the POS without a device; it calls only `/shifts/report/` + `/branches/`, never the biometric settings.
- [DECISION] "Still in" today shows working time *so far* (now − last clock-in) as in the approved layout; the API's `worked_seconds` stays closed shifts only.
- [DECISION] Work hours live under Devices & setup: Rules → Work hours (start / end, late grace, half day below N hours; "End before start = ends next day") and a Shift times list (own times / "Use shop default").
- [CODE_FACT] The browser pane was hidden overnight, so button presses in the local check went through elements (field-test rule), not screen positions.

Verification: web 849 tests (23 new), tsc, eslint clean; backend 1140 tests + all gates. Local browser on `biolab` (shop hours 9:00–18:00, grace 10, half day < 4 h; biju own 16:00–01:00): yesterday — anu 9:02 AM → 9:10 PM, Working 10h 38m, Break 1h 30m, Total 12h 8m, Present; biju 4:00 PM → 1:15 AM (next day) Present, not early; rafi Half day, Late 20m, Early 5h; salim Absent. Today — simulator punches: anu Half day, rafi Still in "so far", others Not in yet; owner without shifts / device ID not listed. Summary 1–27 Oct adds up (Present 17 · Half day 5 · Absent 3 · Late 5 · 114h 27m). Phone 375 px: no page scroll, table scrolls in its box, sticky staff column.

## 2026-10-28 — One POS top bar + bill strip on Billing (web)

Asked 2026-10-28 (owner, at bigdaycafe): "some menu click, header gone — I want the header always",
a better counter screen, and Floor + Quick bill on one screen. Picked design B (table strip) with
small photo tiles from three options (canvas https://claude.ai/artifact/Bk51LxgcdCqHRSV4qowhoL).

- [CODE_FACT] Cause: each POS page drew its own `<header className="topbar">` (Quick bill had Open orders / Floor / Bills / Day; Bills and Day only "Back to floor"; Open orders Refresh / Back; ticket Shortcuts / Back), `layout.tsx` had none, and `.topbar` was `position: relative`, so it also scrolled away on long pages.
- [DECISION] One `PosTopBar` on every POS screen: tabs Billing · Floor · Open orders N · Bills · Day (plan modules + roles as before), page controls as children, printer pill, Full screen icon, Shortcuts, name menu (Clock / Admin / Account / Sign out moved off the Floor's bar). Sticky from 861 px. `OpenOrdersButton` removed.
- [DECISION] `BillStrip` under the bar on Billing and the ticket: Counter · + Takeaway · open takeaways · every table · All tables. Chips show items + age + LATE, not money (no running total on the order API). Reserved → Floor; free → `POST /orders/` like the Floor.
- [DECISION] `lib/pos/liveFloor.ts`: one shared 8 s poll of `/orders/?active=1` (+ `/tables/floor/` while a strip shows), kept across pages; the Floor publishes what it loads. Quick bill's own open-count poll removed.
- [WORKAROUND] The ticket's leave-with-open-bill sheet guarded only Back; the bar and strip add exits, so a capture-phase click guard on them holds the tap and replays it after the answer (labels now "Leave bill open" / "Discard & leave").
- [DECISION] Tiles (Billing photo cards + ticket menu): photo left, name + price right, ".00" dropped, only an OPTIONS tag (a range already says sizes) — ~30 dishes on 1366 × 768 instead of 12.
- [CODE_FACT] `e2e/pos-flow.spec.ts` checked for a free table before the Floor had loaded its tables and then fell back to New takeaway, which sends a cashier to Quick bill: it now waits for the table tiles. Its menu-item locator matches the new price text ("₹50 · One").

Verification: web 867 tests (21 new), tsc, eslint clean, `next build` OK; e2e pos-flow, pwa, security-headers pass on the production build (democafe, e2e users; no ft-* shop touched). Local browser at 1366 × 768, 1280 × 800 and 375 px: same bar on Floor, Billing, ticket, Open orders, Bills, Day; bar stays at top while the Floor scrolls; strip opens T4's ticket with T4 ringed; leaving T4 with its open bill asks first from the Counter chip and the Billing tab ("Stay on bill" kept it); no sideways page scroll.
- [DECISION] Review (same night): the ticket still had its left category rail and a 3-column grid, so Counter ↔ table moved the menu. The ticket now uses Quick bill's chips, `.quick-grid`, list rows when most dishes have no photo (`prefersMenuList`) and the same bill column width; the rail CSS is gone. Re-checked: tsc, eslint, vitest 867, `next build`, e2e pos-flow / pwa / security-headers on the production build. democafe's Coconut stock was topped up (+20, "e2e test stock top-up") because open test orders had reserved it all and pos-flow's first plain dish could not be added.

## 2026-10-28 — Bill preview + table totals endpoints (backend)

Asked 2026-10-28 for the ticket redesign: the table bill shows Subtotal / GST / Total before its
bill is opened, and the bill strip shows money per table ("₹724 · 25m"). Contract:
quick-bill.md § Bill preview and table totals.

- [CODE_FACT] Before this the only priced preview was `GET /orders/open/` (`open_orders.bill_previews`), which prices every open **no-bill** order of the branch — no way to price one ticket, nor a table that already has a bill (split / printed and waiting).
- [DECISION] `GET /orders/<id>/bill-preview/` → `{data: BillPreview | null}`: `bill_previews` for that one order (only unbilled non-void lines, so it works on split / partly billed orders); `null` when nothing is unbilled or the order is closed. Scoped like `GET /orders/<id>/` (tenant only, not filtered by the branch header); `Cap.ORDERS_READ`.
- [DECISION] `GET /orders/totals/` → `[{order_id, unbilled_total, bill_due, currency_code}]` for every active order of the request branch (the `?active=1` set), newest first, max 100 (`OPEN_ORDERS_CAP`). `bill_due` = Σ `invoice_amount_due` of the order's open bills, found by the rule of `services._open_invoice_ids` (its `invoice` + the bills its lines are on, any line status). Table money still to come = `unbilled_total + bill_due`.
- [CODE_FACT] New `billing.selectors.open_invoice_dues(tenant, ids)` (open bills + payments, two queries) keeps the amount-due rule in billing; the orders side only collects invoice ids from the prefetched lines.
- [CODE_FACT] Query counts (tests pin them): bill-preview 6 (shop, branch, token, order, lines, fallback tax rate); totals 8 whatever the number of orders (+ open bills, payments). No model change, no migration.

## 2026-10-28 — Table bill panel = Quick bill's bill (web, design B second slice)

Owner, 10:30, with bigdaycafe screenshots: "design not matching B … still old floor kitchen is present".
The first slice (1ecc170) shared the bar, the strip and the menu, but the table bill on the right was
still the old panel. Picked: full match, Floor tab hidden for billing staff, money on the chips.

- [CODE_FACT] Cause: Quick bill and the ticket are two pages with two right-hand panels (`quick-cart` vs `ticket-check`); the first slice only touched what sits above / left of them.
- [DECISION] The ticket's right column is now a `quick-cart` panel: header (Table T4 · LATE · seats · waiter · status · order no. · Move), `TicketReceipt` slip (rows open their controls on tap: `TicketLineActions` pulled out of `TicketLineRow`), Send to kitchen · N new, Print bill / Cash / UPI tiles, Card · Split pay · Discount · More. `MoreMenu` / `TileIcon` moved to `BillPanelBits` so both panels share them.
- [DECISION] One tap = the old proven steps chained (send-kitchen → `POST /orders/<id>/bill/` → payment → close), not `/checkout/`: the old steps queue offline, checkout is online-only. New lines go to the kitchen before any bill, like checkout does.
- [DECISION] Split pay / Discount open as `BillToolSheet` sheets (inline boxes squeezed the slip off a 768 px screen); No charge / Customer-GST sit on the "Bill open" line (no sheet inside a sheet).
- [WORKAROUND] On desktop the table slip scrolls as one (items first): a pinned open-bill summary (CGST / SGST / round off / paid / due) left no room for the items at 768 px.
- [DECISION] Keys follow Quick bill on the ticket: F4 print bill, F8 cash, F9 UPI, F6 discount, F7 split; F2 stays send. F9 New takeaway is Floor-only now.
- [DECISION] Chips: `stripAmounts` = unbilled_total + bill_due from `GET /orders/totals/` (polled with the floor while a strip shows), "₹724"; no totals → item count. Receipt screen got the top bar (no-print).

Verification: see the commit (web tsc / eslint / vitest, next build, e2e pos-flow on the production build; backend suite).

## 2026-10-29 — Table bill: no print screen; red "printed" marks

Owner: "print and cash, card etc going print bill showing screen — no need, follow Quick bill; print bill printed red marking needed". Picked: stay on the table after paying; red mark on the slip and on the chip.

- [CODE_FACT] Cause: after a table bill closed, the ticket page still did `router.replace('/pos/receipt/<id>')` (from before the print app), although `close_invoice` already enqueues the bill on the bill printer (`enqueue_bill_if_enabled`) — Quick bill relies on that. Print bill also jumped to the receipt on `no_bill_printer`.
- [DECISION] Paid → stay: green PAID stamp + "Paid ₹X · Bill N · CASH" + Print again (ORIGINAL via `/print/`, else DUPLICATE via `/reprint/` with the `reprint` approval — both to the printer). No bill printer → a message, never the screen; More → Print from this device stays for that case.
- [DECISION] Open printed bill → `TicketReceipt` `stamp` (Quick bill's `.qr-stamp`, red); `GET /orders/totals/` gains `bill_printed` (pre-bill marker on an open bill, same query) → red PRINTED chip (`stripPrinted`).

## 2026-10-29 — Superadmin "Clear data": soft-clear a shop module by module + restore

Owner: "is there clear data option to select specific module data and clear it in superadmin with soft delete?" There wasn't (only Clear demo = the demo pack, and Delete shop = everything, for good). Picked: build it, all modules, with Restore, and Clear demo stops deleting recipes.

- [DECISION] Superadmin → shop → Shop details → **Clear data**: tick menu · add-ons · kitchen notes · tables · stock · suppliers · staff · branches · tax rates, type the shop code → those rows get `is_active=false`, like the shop admin's Remove. Never touched: orders, bills, credit notes, cash desk, stock movements, purchase docs, attendance, print jobs, audit. Contract `ops-admin.md` § Clear shop data.
- [DECISION] New `ShopDataClear` (core, tenant-owned, migration 0030) keeps the hidden ids, released quick codes and recipe links. Restore switches back on exactly those rows that are still off, once (409 `already_restored`); skipped ones (code taken, 40-note limit, link gone) come back as plain-words `restore_notes`.
- [DECISION] Same keep-rules as the one-by-one Remove: owner + MeelMate staff logins kept, default branch kept, default tax rate kept; tables refused (409 `tables_in_use`) while a table ticket is open. Tax rates also keep any rate an active item still uses; menu runs first, so ticking both frees them.
- [CODE_FACT] A hidden stock item still gates sales: `assert_menu_qty_available` → `recipe_requirements` reads every `RecipeComponent`, active stock or not ("Insufficient stock for Milk" that nobody can top up). So clearing **stock** sets its recipe links aside in the clear (deleted, saved) and restore re-creates them. The one-by-one stock Remove has the same trap today (not changed here).
- [CODE_FACT] Why Clear demo deleted recipes: Admin → Stock → Recipes listed every link, so hidden demo dishes would still show ~30 recipes. Now `GET /inventory/recipe-components/` lists links of active menu items only, and Clear demo keeps the links (Load demo brings them back via `update_or_create`).
- [WORKAROUND] Clear demo (and this clear) hide staff with `.update()`, which skips `User.save` and so never signed them out; both now call `revoke_all_tokens` for each.

Verification: backend `apps.core.tests.test_ops_clear_data` 11 new; web tsc + eslint clean, vitest `opsClearData` 6 new. Local (`:3001` → `:8000`, throwaway shop `cleartest`, deleted after): ticked Menu / Tables / Stock / Staff → "Cleared: Menu 24 · Tables 8 · Stock items 6 · Staff logins 3"; DB 0 active of 18 items / 8 tables / 6 stock, owner only, 33 recipe links + code "7" saved; Restore → all back, 33 links, "7" on Ada pradhaman; 375 px no sideways scroll.

## 2026-10-29 — Table bill: more room for the items

Owner (bigdaycafe screenshot): "the bill area is very small"; asked whether No charge / Customer-GST can be switched off per shop.

- [CODE_FACT] Cause: the ticket's error / note banners and the KOT chip sat above the whole layout (pushing the bill panel down), and the Bill open box carried two full buttons; at 1366 × 768 the slip kept ~1½ rows.
- [DECISION] Messages are fixed pop-up notes bottom-left (`.pos-toasts`; note fades 6 s, error until ✕, `KotPrintStatus fadeDoneAfterMs`); Bill open = one line (`.tb-billbar`); No charge / Customer · GST open from More (`hideTrigger` + `openRequest` on `BillNoChargeButton` / `BuyerDetailsButton`). Slip 120 → 291 px at 768 px.
- [CODE_FACT] There is no plan module or shop setting for No charge / buyer GSTIN; kept reachable in More (B2B GSTIN bills must stay possible for registered shops) instead of adding a switch.

## 2026-10-29 — Service speed: backend (kitchen times, cooking time switch, cook times sheet, report)

Owner asked for a Service speed report (table time + kitchen time) and red late tickets on the KDS. Contract `docs/v2/types/service-speed.md` (§ "Backend notes" = as built).

- [DECISION] `OrderLine.sent_at` / `ready_at` (orders 0015, nullable, no backfill). `send_to_kitchen` stamps one `now` on every line it fires, so one send = one `(order, sent_at)` — Send kitchen, quick sale, quick-add, checkout and their offline replays all fire through it (grep found no other place that sets preparing / ready / served). `set_line_status` sets `ready_at` on the first ready (or straight to served), keeps it on ready → served and served → ready, clears it on a recall to preparing; a screen bumping a never-sent line stamps its own `sent_at`.
- [DECISION] `MenuItem.cooking_time` (db_default true) + `cook_minutes` (1–180, DB check constraint; catalog 0012). Normal minutes = learned median (≥ 5 lines in 30 days, 30 s – 90 min, void out) else `cook_minutes` else none; item JSON adds `normal_minutes`, `normal_source` and (not in the first contract) `learned_lines`.
- [CODE_FACT] The learned median is one grouped SQL query for any number of items: a custom `PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM ready_at - sent_at))` aggregate (`orders/kitchen_times.py`, Postgres only), which equals `statistics.median`. Menu list, KDS poll and report each spend one query on it; partial indexes `(tenant, sent_at)` / `(tenant, menu_item, sent_at)` WHERE sent_at IS NOT NULL (orders 0016, CONCURRENTLY like 0007).
- [DECISION] Cook times sheet: `GET /catalog/items/cook-times.xlsx` / `POST /catalog/items/cook-times/` (.xlsx or .csv), owner / manager only, all-or-nothing in one transaction with the shop's active items locked; 400 `sheet_errors` details = `[{row, message}]`. New dependency `openpyxl>=3.1.5,<4` in backend/requirements.txt (installed into the running dev container by hand; the deploy builds it from requirements).
- [CODE_FACT] Table time needs the order's LAST closed bill: one grouped query on billed table orders with `GREATEST(MAX(line bills' closed_at), Order.invoice.closed_at)` in HAVING, plus a WHERE prefilter "has a bill closed in the range" so it never scans the shop's whole order history.
- [CODE_FACT] `GET /catalog/items/` was already not a fixed number of queries before this change: `MenuItemSerializer.get_tax_rate` → `resolve_tax_rate` → `shop_tax_rate(tenant)` runs per item without a tax profile (36 vs 27 queries for +5 items in the test shop). Not fixed here; the new normal minutes cost one query whatever the count (test pins the order-line queries).
- [CODE_FACT] The sheet's `Content-Disposition` file name reaches the browser in production (web calls same-origin `/api/v1`), but not in local dev (:3000 → :8000 is cross-origin and `CORS_EXPOSE_HEADERS` lists only `x-request-id`) — same as the attendance CSV export; the web needs its own fallback name there.

Verification: new tests `apps.orders.tests.test_kitchen_times` (24), `apps.catalog.tests.test_cook_times` (19), `apps.reporting.tests.test_service_speed` (13); full backend suite on `test_speed` 1223 OK; `makemigrations --check`, `manage.py check` clean. Dev DB migrated (additive columns only).

## 2026-10-29 — Service speed: web side (Reports tab, Menu cooking time, late KDS tickets)

Owner asked for table turnaround + kitchen time; picked: table time from the first item sent to the kitchen, normal time learned from 30 days (Excel sheet for a new shop), Cooking time on/off per item, KDS ticket red when late. Contract: service-speed.md; design artifact https://claude.ai/artifact/1wsGikTyHNcVEgjZTRKSQp.

- [DECISION] KDS: `lib/kds/timing.ts` per send (same `sent_at`): due once past the slowest waiting cooked line's `normal_minutes`, late 5 min after; the card shows its age (30 s board tick). Ready lines and cooking-time-off lines never count.
- [DECISION] Admin Menu: a second switch per card (Cooking time, one tap, PATCH `cooking_time`), "Normal minutes" in the item drawer (blank = learn; shows the learned value and order count), **Cook times sheet** drawer (download .xlsx → fill → upload; row errors listed, nothing saved on error).
- [DECISION] Reports → Service speed (`ServiceSpeedPanel`): tiles (usual, vs previous period, lunch / dinner rush from by_hour, slowest hour, on time %), by-hour bars, length buckets, longest 5, slow dishes vs own normal; "left out" explained when nothing counts (tests paid in < 5 min).
- [CODE_FACT] Checked live on democafe: Tender coconut normal 1 min → KDS ticket Due at 2 min, Late at 6 min ("Late 5 min"), Ready → normal; paid → report table 7 min, kitchen 7 min, on time 0 %. Test minutes reset afterwards.

## 2026-10-29 — Superadmin Modules tab rebuilt (module switches slice 2, web)

Owner picked the area-card design (presets row, five area cards, impact popup before every switch). Contract: plan-modules.md (redesigned 2026-10-29).

- [CODE_FACT] The web keeps no copy of the catalog or presets any more: `useModuleCatalog` (`lib/admin/useModuleCatalog.ts`) loads `GET /ops/modules/` once per page session; `lib/admin/planModules.ts` only has the pure cascade / describe / diff / impact helpers that run on it. Shop logins can't read the ops catalog, so the "Not available" names live in `planGates.MODULE_LABELS` (keep equal to the contract's Label column).
- [CODE_FACT] The preview API compares with the *saved* set, not the draft. The switch popup therefore shows only the server blockers / notes / counts for keys this click touches (`buildImpact`), while the Save summary uses the server's own turn_on / turn_off lists (`serverDiff`). Save sends `confirm_core_off` when either side says a core switch goes off; 409 `module_blocked` keeps the draft and lists the blockers with the Ref.
- [DECISION] A module switch is a `<button role="switch" aria-checked>`, not a checkbox: a click opens the popup and the draft changes only on confirm. The Menu page availability switches keep the old checkbox + `.plan-module-switch-track` classes.
- [CODE_FACT] The popup renders inside a workbench `.panel`, whose `.panel h2` rule restyles the confirm card title; `workspace.css` undoes it for `.plan-impact .mpin-title`.
- [CODE_FACT] ~~describe tie rule in action: Restaurant + Shifts + Audit log read "Counter shop + 2 extras".~~ Superseded the same day; see the `[DECISION]` on the label rules below.

## 2026-10-29 — Module switches redesign, slice 1 (catalog, presets, preview, stop-first checks)

Plan: `~/.claude/plans/now-i-want-plan-buzzing-lake.md` (slice 1 of 6). Contract: `docs/v2/types/plan-modules.md` (redesigned).

- [DECISION] 20 switches in 5 areas (core, restaurant, stock, team, business). New keys `catalog.menu`, `core.staff`, `reports.sales`, `inventory.purchasing`, `inventory.waste`, `inventory.transfers`. `ModuleDef` now carries `area`, `core`, `affects` (popup lines) and `note` (off-note); `required_in_small` / `group` / `PAGE_MODULE_KEYS` / `SMALL_REQUIRED` are gone (nothing outside core used them; migration 0024 keeps its own frozen copy).
- [DECISION] Core = Menu, POS billing, Bills and refunds, Reports, Staff, Shop profile, Tax (GST) = the Basic preset (default for new shops from `POST /ops/tenants/`). Turning a core switch off is allowed but PATCH needs `confirm_core_off: true` (else 400 `core_confirm_required`). Presets basic / counter / restaurant / everything; `small` → `restaurant`, `big` → `everything` still accepted on input.
- [DECISION] Tax off = no GST on new bills (Bill of supply, same path as the `unregistered` regime) — enforced in slice 3. So migration part 1 turns `settings.tax` ON for every plan (every live shop charges GST today), and stop-first checks refuse Tax off for a GST-registered shop (GSTIN on the shop or an active branch, regime regular / specified premises) and refuse any Tax change while bills are open.
- [DECISION] Switches will be enforced by the server (403 `feature_disabled`, slice 3). Slice 1 adds no endpoint gating; it only changes the catalog, ops API and data.
- [DECISION] PATCH `…/features/` runs checks + write + audit in one transaction with the shop row locked; 409 `module_blocked` (`details.blockers`) wins over 400 `core_confirm_required`. A save that changes nothing writes no `plan.modules.update` row (the superadmin page re-saves on every Save). Trial changes are audited `tenant.trial.update` only when the days left change.
- [CODE_FACT] `describe_preset`: Counter and Restaurant are both 11 switches, ~~tie → earlier preset (Counter)~~. Superseded the same day; see the `[DECISION]` on the label rules below.
- [CODE_FACT] `resolve_features` puts parents in *before* dropping orphans, so `resolve_features(everything − branches)` brings Branches back (Transfers pulls it). To turn a parent off use `apply_toggle(..., False)`, which cascades the children out.
- [CODE_FACT] `Tenant.has_feature` reads `Tenant.enabled_feature_keys()`. The cache is opt-in: `TenantMiddleware` calls `enable_feature_cache()` on `request.tenant` (fresh instance per request → one plan query per request), cached as `(plan_id, keys)`; `set_tenant_features` (via the overridden `refresh_from_db`) and a changed `plan_id` reload it. Other instances read fresh every call. First try cached every instance and broke `reporting.test_service_speed` (flips a `PlanFeature` row mid-test and reuses the setUpTestData tenant), the same trap as services / Celery tasks holding a tenant across changes.
- [CODE_FACT] `provision_trial_tenant()` keeps defaulting to the old "small" shape (`restaurant` now): test fixtures in orders / reporting rely on the kitchen screen and tables being on. Only the ops API defaults to `basic`.
- [CODE_FACT] `bootstrap_pos_demo` used to `get_or_create` page keys after `provision_trial_tenant`, which already upserts every catalog key, so the extras never applied to a fresh democafe; it now passes the full set (everything except Printers and Attendance machine) at create.
- [WORKAROUND] The current superadmin web (before slice 2) keeps its own 14-key catalog: toggling a switch there drops the new keys from the PATCH `features[]`, so core keys (`core.staff`, `reports.sales`) turn off and the API answers 400 `core_confirm_required`. "Save" without a toggle still works (the list holds all keys). Slice 2 (web, built the same day) reads the catalog from the API; ship the two together.

### 2026-10-29: shop label rules (owner choice)

- [DECISION] A shop's switch-set label reads "Everything except X" (or "X and Y") when only 1–2 switches are off from Everything. Otherwise it is "nearest preset + N extras", and on the Counter/Restaurant tie (both 11 switches) Restaurant wins. democafe (19 of 20) went from "Counter shop + 8 extras" to "Everything except Attendance machine". `describe` now always carries `missing` (empty except in the "except" case). Same rule in `plan_modules.describe_preset` and web `describePreset`.
- [CODE_FACT] `ModuleImpactSheet` focuses Cancel (at the foot) for risky confirms, which scrolled a tall sheet (Menu off lists 14 switches) to its end. It now resets `scrollTop` to 0 after mount, so it opens at the title. The shared `useDialog` is unchanged.

## 2026-10-29 — Ticket: leaving a table never asks

Owner saw "Discard the open bill?" when switching from T2 to another table and asked if the bill is lost (it isn't: only the draft invoice goes, the order and its items stay). Asked: no pop-up when switching tables. Contract: quick-bill.md § Leaving an open bill.

- [DECISION] The leave sheet (Leave bill open / Discard & leave) is gone for every exit (Back, tabs, strip chips, Account). `lib/pos/leaveBill.ts` `discardsOnLeave(bill, otherUnbilled)`: a draft bill (open, online, no payment, not printed, no bill discount / service charge / customer details / whole-bill NC, holds every item) is discarded on the way out, so the next Cash / UPI / Print bill makes the same total; any other open bill stays open. Item adjustments live on the order lines, so they survive a discard and don't block it.
- [DECISION] A seat / picked-items bill while other items wait stays open (the split was on purpose), as does a bill with something typed on it: silently dropping a bill discount or GST customer details would lose work the old sheet at least warned about.
- [CODE_FACT] The leave discard calls `POST /billing/invoices/<id>/discard/` without `withManagerApproval`: a 403 (printed on another device since the ticket loaded), offline or any other refusal leaves the bill open and the tap still goes through. A `leaving` ref swallows taps while the discard runs, so a double tap can't navigate twice.

## 2026-10-29 — Module switches slice 3 (server refuses)

Plan: `~/.claude/plans/now-i-want-plan-buzzing-lake.md` (slice 3). Contract: `docs/v2/types/plan-modules.md` § Server gating map (+ `shop-profile.md`, `print-jobs.md`, `reporting.md`).

- [DECISION] One gate: `HasPlanFeature` reads `view.required_feature` (key · tuple = all · dict by method / `read` / `write` / `*` · callable `(request) -> spec`) and raises `ModuleDisabled` → 403 `{code: feature_disabled, message: "<Label> is turned off for this shop.", details: {module}}`. `exceptions.envelope_exception_handler` copies `exc.error_details` as the whole `details`. Biometric's own `HasBiometricFeature` / `BiometricFeatureOff` are gone (`HasBiometricFeature` is now an alias of `HasPlanFeature`).
- [DECISION] The map is central: `apps/core/module_gates.py` `ROUTE_MODULES` (URL name → spec) + `OPEN_ROUTES` (URL name → why it stays open). `config/urls.py` calls `install_module_gates(urlpatterns)`, which sets `required_feature` on each DRF view class and appends `HasPlanFeature` after the existing classes (login → membership → role → module). `test_module_gates.test_every_api_route_is_classified_once` fails for any `/api/v1/` route in neither map, so a new endpoint has to be classified. Chosen over per-view decorators so the gating map is one readable table (mirrors the doc) and the busy POS view files needed no edits.
- [DECISION] Billing split: everything the POS counter does (order, quick sale, bill detail / lines / pay / close / settle / discard / buyer / receipt / receipt print / `…/print/` / `…/reprint/`) is `billing.pos`; bill history list (`GET /billing/invoices/`) and every credit-note endpoint is `billing.bills`. Reprint stays POS because the POS receipt page's Print again uses it and Bills needs POS anyway.
- [DECISION] `/reporting/day/` is also the always-on dashboard summary: with Reports off only the dashboard window passes (no branch, ends today, ≤ 7 days); `/reporting/staff/me/` (POS floor chip) is `billing.pos`; `item-profit/` needs Reports + Stock. `/shifts/report/` is open while Shifts **or** the attendance machine is on (Admin › Attendance reads it).
- [DECISION] Printers off is handled where jobs are made, not at the endpoint: every enqueue in `printjobs.services` checks `printers_on(tenant)`; `bill_printer_available` is false, so `POST …/print/` answers 409 `no_bill_printer` (the POS already falls back to the browser receipt on that code — a 403 would have shown "Not available"). Agent poll stays open and answers `[]` after `touch_agent_poll`, so a NEW app still auto-enables Printers. `kitchen_in_use` = (`print_kot_on_send` and Printers) or KDS.
- [DECISION] Tax off: `billing.legal.tax_module_on(invoice)` (open bills only) feeds `tax_context` → `no_tax`, `document_type = bill_of_supply` → BS series at close, receipt BILL OF SUPPLY without GST rows. Closed / void bills are never re-read against the switch.
- [DECISION] Per-field `PATCH /tenant/settings/`: `SETTINGS_FIELD_MODULES` (shop profile fields → `settings.shop_profile`, `waiters_can_bill` → `core.staff`, `paid_bill_print` → `hardware.print`), checked after the role check, before any validation; one off field refuses the whole PATCH.
- [DECISION] In code (not the route map): order with `table_id` → `tables.floor` in `orders.services.create_order` (covers every caller); Kitchen-role login needs `orders.kds` (400 `staff_error`, `staff_services.create_staff_user`); public shop page `categories: []` while Menu is off; day report drops `shifts_*`/`shift_hours`, `occupied_tables`, `low_stock_*` keys when their switch is off; demo seed (`seed_kerala_cafe`, `bootstrap_pos_demo`) seeds tables / stock + recipes / supplier / kitchen login only with Tables / Stock / Purchasing / Kitchen screen.
- [CODE_FACT] The gate costs one `PlanFeature` query per gated request (the per-request cache from slice 1); two query-count tests (`orders/test_bill_preview_totals`) went 6 → 7 and 8 → 9 for it. `tax_module_on` on a bill whose `tenant` is not `request.tenant` reads the plan uncached (one query per recalculation).
- [WORKAROUND] ~30 test fixtures passed narrow `features=` sets (e.g. `{"billing.pos", "hardware.print"}`) that silently had Tax / Bills / Tables off; before slice 3 that changed nothing. They now name the switches they exercise (`settings.tax`, `billing.bills`, `tables.floor`, `hardware.print`, stock sub-modules, `staff.shifts`, `reports.audit`, `tenant.branches`) or use `preset="everything"` (tenant-isolation sweep, platform pagination). `test_item_profit` turns Stock on only after its sales so the oversell check doesn't refuse them. `test_ops` now expects no demo tables / kitchen login for a Basic shop, `test_branches` expects 403 `feature_disabled` for the second branch.

## 2026-10-29 — Module switches slice 4 (shop-side web)

Plan: `~/.claude/plans/now-i-want-plan-buzzing-lake.md` (slice 4). Contract: `docs/v2/types/plan-modules.md` § UI gating (web).

- [DECISION] One shared features store, `web/src/lib/shopFeatures.ts`, for Admin, POS and KDS (posFrame pattern): one `GET /tenant/me/` per sign-in (scope `surface:slug:token`), 5 min TTL (Admin 60 s, re-checked through the cache on every page change), device copy per shop in `localStorage` `meelmate.shop.features`. Surface hooks `useTenantFeatures` / `usePosFeatures` / `useKdsFeatures`. Replaces the separate `/tenant/me/` calls in `useTenantFeatures`, `usePosFeatures`, `posFrame`, `printGate`, `/pos`, counter, floor, open, KDS board; login pages prime it (`primeShopFeatures`). A counter page load now asks `/tenant/me/` once (was three times).
- [DECISION] Item gates are strict (`has()` false until known: no flash of switched-off menus; nothing known after a failed check → only always-on items). Whole-page gates (`page()`) wait while loading, wait while only a stale device copy lacks the switch (it may have just been turned on), and let the page through when nothing could be read (offline first visit): the server is the real gate and its 403 shows "Not available".
- [DECISION] Admin no longer redirects a switched-off page to `/admin`: the shell shows `PlanModuleUnavailable` (new `layout="panel"`, "Back to dashboard") in place of the content, with the page's own heading. Same for a deep link, an old open tab and a 403 just now; the landing can never bounce into a gated page.
- [DECISION] POS gating lives in one place, `components/pos/PosModuleGate.tsx` in the POS layout: `featuresForPosPath` → `billing.pos` for every page but the login, plus Floor → `tables.floor`, Bills / credit notes → `billing.bills`, Day → `billing.day_close`. POS off → session cleared + full unavailable screen (as before); a page's switch off → top bar + panel + "Back to <this device's POS home>". Pages lost their own `moduleDenied` code. Nothing mounts until the stored session is read, so no page mounts twice and no switched-off endpoint is called.
- [DECISION] `posHomePath` returns `/pos/open` for a role that can't bill in a shop without Tables, and never the Floor for a billing role while Tables is off (even with a saved "floor"). `openOrdersBack(from, home, hasTables)` returns null when Open orders is home. Error pages, the legacy `/pos/table/<id>` redirect, the receipt Back fallback and the superadmin local POS preview now go to `/pos` (the entry picks the home) instead of `/pos/floor`.
- [CODE_FACT] `apiErrorFromResponse` (every surface client) keeps the server's `feature_disabled` message (no "You don't have permission" prefix) and fires `meelmate:feature-disabled`; `featureDisabledModule(err)` / `isFeatureDisabled(err)` / `onFeatureDisabled()` in `apiCore.ts`. The store drops the module at once (fresh) and re-asks `/tenant/me/` at most every 10 s, so an old tab hides the screen without a reload. Checked in the browser by dispatching the event on POS Bills / Floor and Admin Staff (democafe / printlab): panel at once, page back after the re-check.
- [CODE_FACT] Kitchen rule on the POS: `kitchenInUse = kds || (printers && kotOnSend)` (`printGate.ts`); KOT-on-send kept true with Printers off no longer shows "Send to kitchen". The print gate fetches `/print-jobs/settings/` only while Printers is on.
- [CODE_FACT] Tax off: the counter's own estimate (`estimateQuickTotal`) took the regime only, so a regular-regime shop with Tax off would have shown GST and sent an `expected_total` the server (Bill of supply) refuses with 409 `total_changed`. `QuickTaxContext.tax_enabled` (from `settings.tax`; left out while unknown) now turns GST off; Remove items uses the bill's own `document_type`. Receipt / BillSummary already render `bill_of_supply` without GST rows.
- [CODE_FACT] Day report keys `shifts_*`, `occupied_tables`, `low_stock_*` are optional in `DayReport` (slice 3 leaves them out while the switch is off); Reports CSV skips absent rows; panels / tiles follow their switch.
- [DECISION] Followed the slice-3 server map where it differs from the plan text: the POS floor "My day" chip stays with POS billing (`/reporting/staff/me/` is `billing.pos`), not Reports.
- [CODE_FACT] Popup wording (found in the browser check): the Kitchen screen off-note "KOT still prints if Printers is on." is left out when Printers ends up off too (`module_checks._NOTE_NEEDS`, web `NOTE_NEEDS` in `buildImpact`), and kept-data counts say "1 supplier" / "2 suppliers" (`_COUNTS` carries one + many labels).

## 2026-10-29 — Module switches slice 5 (shop report + apply)

Plan: `~/.claude/plans/now-i-want-plan-buzzing-lake.md` (slice 5, step 1). Contract: `docs/v2/types/plan-modules.md` § Moving live shops to presets.

- [DECISION] No "migration part 2". Live shops move with an explicit command instead: `manage.py modules_preset_report` (read-only, the owner approves shop by shop) then `manage.py modules_apply_presets --set <slug>=<preset> [--add/--remove <slug>=<key>] [--confirm-core-off] --yes`. Data differs per server, so a migration would have to guess; the command only touches the shops named on the line.
- [DECISION] Proposal = smallest preset that keeps every switch on today (Everything always fits), so nobody loses a switch. Counter shop and Restaurant are the same size: when both fit, the one that turns on more switches that are "in use but off" wins, then Restaurant (same tie rule as `describe_preset`). When the move is to Everything and the closest smaller preset lacks only 1–2 of the shop's switches, the report says "Everything only because of X" so the owner can pick the smaller preset instead.
- [DECISION] Behaviour flags only for gained switches that change what happens (Stock, Attendance machine, Branches, Tax, Printers); screen-only gains are listed but not flagged. "In use but off" checks (14-day window) are one query each, a second only when the first finds nothing; they show what slice 3's server gating now refuses for that shop.
- [DECISION] `modules_apply_presets` goes through `change_tenant_features` (row lock, blockers, core confirm, AuditLog `plan.modules.update`). The service gained an optional `reason` that lands in the audit payload (`"modules_apply_presets"`); actor is none. Every named shop is planned and checked first; any blocker / missing `--confirm-core-off` / unknown shop, preset or key refuses the whole run. `--yes` saves all named shops in one transaction, so a blocker that appears in between rolls everything back.
- [CODE_FACT] The report (and the apply dry run) runs inside `transaction.atomic()` + `SET TRANSACTION READ ONLY`, then `set_rollback(True)`: Postgres itself refuses a write ("cannot execute UPDATE in a read-only transaction"). Setting read-only is allowed mid-transaction (only going back to read-write is not), and inside a test's savepoint it reverts on rollback, so it works under `TestCase` too (`test_database_refuses_a_write_during_the_report`).
- [CODE_FACT] On the local dev DB most shops have Bills and refunds and Shop profile (core) OFF: those keys existed before the redesign and migration part 1 only added the six new keys, so it never turned them on. Since slice 3 the server refuses Bills / Shop profile for those shops; the report lists them under "core switches OFF" and every proposed move turns them back on.

## 2026-10-29 — Table bill "printed" only when the print app says so

- [CODE_FACT] Before: `print_bill_on_request`, quick sale `bill`, quick-add and quick-remove set `Invoice.pre_bill_printed_at` the moment the pre-bill job was **queued**. With no print app running the job timed out 15 s later ("Timed out after 15s waiting for printer") but the bill kept "printed": bill bar "printed", PRINTED stamp, red strip chip, Reprint tile, a free-to-discard PIN skipped, and `skip_after_pre_bill` skipped the tax invoice, so the guest could get no bill at all. Local democafe had 11 such bills (2026-10-27…29).
- [DECISION] The marker is set by `ack_print_job` on a `printed` ack of a pre-bill (`mark_pre_bill_from_job`), with the total from the slip's payload, not the bill's total at ack time. Pre-bill payloads carry `invoice_id` (the job stays order-linked, `invoice_id` FK null, so the original-bill rules are untouched). A failed / timed-out slip changes nothing: a first slip leaves "not printed", a failed reprint keeps the earlier marker (the guest still holds that slip). Claimed-then-unanswered also does not mark. Browser `receipt/print/` still marks at once (no way to confirm paper).
- [DECISION] A pre-bill on its way (pending / printing) counts as printed for `…/discard/` (`pre_bill_on_its_way`, expires stale jobs first), and the ticket's leave-discard skips while sending, so a tap on Print bill followed by Back never drops the bill the guest is about to hold.
- [CODE_FACT] Ticket page follows the slip with `usePreBillSlip` (`lib/pos/preBillSlip.ts`): bill bar "sending to printer…" + tile "Sending…", then the marker is re-read (only `pre_bill_printed_at`, so a bill form being typed is not reset). `watch(jobId, invoiceId)` takes the bill id because Print bill often opens the bill in the same tap; the first version watched the old (null) bill, missed the app's fast answer and stayed "not printed" — caught in the browser with a real agent + `--virtual-printer`.
- [WORKAROUND] To test the agent path locally: `python3 -m meelmate_print --virtual-printer 127.0.0.1:9101 --virtual-out <dir>` plus `--config <yaml> --run` with `transport: network` to that port and the shop's existing print token; delete the test `PrintAgent` row afterwards, or the shop's Print bill keeps queueing jobs no app takes.

## 2026-10-29 — An empty ticket is not an open order

- [CODE_FACT] Mazak prod showed "#2 · No items · LATE 5D" on the bill strip and "Open orders 1 · 1 late": a takeaway opened on 2026-10-24, before d18bb2f sent billing roles' + Takeaway to Quick bill's cart. `POST /orders/` saved the order and took Token 2 at once; dishes come later, and nothing ever removed an order that stayed empty. Today a role that can't bill (+ Takeaway) and any free-table tap still save the order before the first dish.
- [DECISION] (user) Keep saving at once, but leaving a ticket with no items calls `POST /orders/<id>/drop-empty/`. Never used (no KOT, print, payment) → **deleted**, not cancelled: staff sales (`cancelled_orders`) and the day close's cancelled count would otherwise show a fake cancel every time someone opens a bill and walks away. Used (kitchen saw it, then all voided) → a real cancel "No items left".
- [DECISION] (user) The token goes back only when it is still the newest of today's business date (`last_value == token` → `token − 1`; 1 → 0 also works after a wrap). A later token already out → skipped, so the next guest never gets 2 after 3.
- [CODE_FACT] "Never used" = status still `open` (`send_to_kitchen` moves it on and a void never moves it back, which also covers lines from before `sent_at` existed), no line `sent_at`, no `PrintJob` for the order, no `merged_orders` / `table_links`. Deleting cascades the void lines (so a never-sent void leaves the day report's void count; the `order.line.void` audit rows and `order.drop_empty.removed_lines` keep the trace); `PrintJob.order` / `InvoiceLine.order_line` are SET_NULL.
- [CODE_FACT] Safety net for a closed browser / power cut / old rows: item-less orders are left out of the strip (unless active), the Floor's takeaways, the Open orders count (web) and `GET /orders/open/`, cashdesk `open_orders_count`, the day report's `open_orders` (`orders.selectors.with_items`). A table whose order is empty looks free on the strip but a tap opens that order (no second order).
- [WORKAROUND] Three other sessions were busy in the main folder, so this change was built in a worktree (`../meelmate-empty-order`, branch `v2/empty-order-cleanup`); backend tests there run with `docker run --network meelmate_default --entrypoint python -e DJANGO_TEST_DB_NAME=<own> -v <worktree>/backend:/app -v <main>/backend/config/local_settings.py:/app/config/local_settings.py:ro meelmate-api manage.py test` (own test DB, no clash with the other sessions' runs; `--entrypoint python` skips the image's collectstatic).

## 2026-10-29 — Bill printing is superadmin only

- [CODE_FACT] Mazak live, 8:53 pm: the table ticket's **Print bill** queued a PRE-BILL (`POST …/print/`, marker set), then **Cash** (`payments/` + `close/`) printed the numbered tax invoice — two slips — because the shop's `paid_bill_print` was still the default "always". Not a bug: the pre-bill has no bill number (assigned at close), so "always" prints the real bill at payment.
- [DECISION] User: "give these options to superadmin only", shop Admin hidden (not read-only). New `GET|PATCH /ops/tenants/<id>/bill-printing/` (`IsPlatformSuperuser`, `ops_views.ops_tenant_bill_printing`), audited `tenant.settings.update` with the same `{ before, after, changed }` as before, actor = the superadmin. Superadmin → shop → Printers → **Bill printing** (`OpsBillPrinting`, below Copies per print, Save button like Copies).
- [DECISION] Shop `PATCH /tenant/settings/` with `paid_bill_print` → 403 `managed_by_support` for every role, whole body refused; `GET /tenant/settings/` drops it (an old cached Admin panel then hides itself); `/tenant/me/` keeps it read-only. `BillPrintingPanel` and its test deleted. Not behind `hardware.print` any more (removed from `SETTINGS_FIELD_MODULES`): superadmin can set it with Printers off.

## 2026-10-29 — Bill looks: Classic + Khamang style, heading BILL, 2 cm before the cut

Contract: `docs/v2/types/receipt.md` § Bill looks. Mockup: `docs/v2/design/bill-print-design.html` (from a photo of a Kolhapur restaurant bill).

- [DECISION] Every bill prints the heading **BILL** (was TAX INVOICE / BILL OF SUPPLY / PRE-BILL (NOT A TAX INVOICE) / INVOICE). User's choice after being told that a GST shop's paid bill is a tax invoice in law and the heading is a CA question. `document_type` is unchanged; open bills are told apart by `is_provisional` (it already was: `_is_pre_bill_payload`), so nothing keyed on the heading.
- [DECISION] Two looks per shop, superadmin only: `Tenant.bill_look` classic | khamang (default classic for every shop), `bill_brand_line` (on: "Billing software: MeelMate" last line) and `bill_upi_qr` (off: no Scan to pay QR on bills "for now"). Core 0032 with `db_default`. `GET|PATCH /ops/tenants/<id>/bill-look/` (`core/ops_bill_look.py`), audited `tenant.settings.update` with only the changed fields; Superadmin → shop → Printers → **Bill look** (`OpsBillLook`, at the end of the Printers card).
- [CODE_FACT] GRAND TOTAL looked "congested": the agent printed it with `GS ! 0x01` (double height only), so letters were stretched tall and thin. Agent 1.2.0 prints totals with `GS ! 0x11` (double width + height); when label + amount don't fit half the columns (58 mm: 16) the label prints bold and the amount double size on the next row.
- [CODE_FACT] No space under the last line: `Doc.cut()` fed 2 lines (~8 mm) but the knife sits ~1–1.5 cm above the print head, so the cut landed on the last line. Agent 1.2.0 feeds `CUT_FEED = 5` (~2 cm) before every cut (bills, KOT, credit note, Z / X); the per-printer "Extra paper before the cut" still adds to it. Browser bill: 20 mm bottom padding.
- [CODE_FACT] Agent `Doc.segs()` op prints one line with mixed bold (Khamang "BILL NO   **2627-0001**"); `to_text` joins it, `assert_fits` checks it. Khamang item rows drop `.00` only when every row is whole rupees (`_all_whole`).
- [WORKAROUND] A Tenant field added in code breaks the shared local API (`column core_tenant.bill_look does not exist`, 500s) until `migrate` runs on the dev DB: run it right after `makemigrations` when other sessions use the same container.
- [DECISION] Same evening, user: "reduce the footer margin to half", every bill in both looks → agent 1.2.1 `CUT_FEED = 3` (~1.3 cm; 2.5 lines can't be fed portably, `ESC J` units differ per printer), browser bill 10 mm.

## 2026-10-29 — Counter pay-later bill kept on leave · ticket = Counter look · faster switching

- [CODE_FACT] Mazak prod 21:55–21:56 IST (`docker logs code-api-1`): Print bill · pay later for #6 with the printer offline, open #6's ticket, tap away → `POST …/discard/` → the bill left Unpaid (2 → 1). Since 4d18d8a an unprinted slip leaves `pre_bill_printed_at` empty, and ee0cf0f's `discardsOnLeave` drops any unprinted untouched bill on leave; nothing told a counter pay-later bill from a ticket draft. Owners/managers approve themselves, so the server's PIN rule alone never stopped it for the owner login.
- [DECISION] (user) `Invoice.pay_later` (quick sale `bill` only): never discarded on leave, and `…/discard/` needs `Approval.DISCARD_INVOICE` as for a printed bill. A bill the ticket makes for a counter-held order stays a normal draft. Migration 0013 backfills open bills whose order is `is_quick_bill` with the same `client_uuid` (quick sale gives order and bill the same one; a ticket bill gets its own). Bills from a quick sale without `client_uuid` cannot be told apart and are left unmarked.
- [CODE_FACT] Why the two screens looked different: `/pos/counter` and `/pos/ticket/<id>` are separate pages; Counter had Top sellers, Unpaid, Cash given and `width: 100%`, the ticket `width: min(1440px, 100%)` (centred with dark margins on a 2560 px counter screen). Now shared: `lib/pos/topSellers.ts`, `lib/pos/unpaidBills.ts` (ticket's Unpaid pick → `/pos/counter?settle=<id>`, rows carry `data-leaves` so the ticket's leave guard sees the tap).
- [CODE_FACT] Why switching felt slow: every strip tap re-fetched items, categories, `/tenant/settings/`, kitchen notes (+ top sellers on Counter), and the ticket chained order+menu → invoice → 200 ms timer → bill preview, each new order/invoice URL adding a CORS preflight. `lib/pos/menuStore.ts` keeps the menu per sign-in (fresh 60 s; on the ticket an aged one refreshes after the order is up, since the 1 vCPU droplet's sync gunicorn workers make parallel extra calls slow the order call); the ticket fetches the order with its bill (or preview) in one round using `liveFloor.knownOpenOrder`. Local check (worktree, 2560 px): Counter → ticket shows menu + bill ≈ 0.25 s after the tap (dev mode), fetches only order + invoice + per-screen pollers.
- [WORKAROUND] Browser check from a worktree without touching the shared local DB: `createdb meelmate_ct` + `pg_dump meelmate | psql meelmate_ct` inside `meelmate-db-1`, worktree API container on :8020 with `DJANGO_DB_NAME=meelmate_ct` and a mounted `config/settings_ct.py` adding `http://localhost:3005` to CORS, web on :3005; drop the DB copy afterwards. A hidden Browser pane pauses the POS polls (`visibilityState` hidden): front the tab before testing the strip.

## 2026-10-29 — Cook times are superadmin only

- [DECISION] User: "cook time as menu in the superadmin only" (picked: own Superadmin section, gone from shop Admin). Superadmin → shop → **Cook times** tab (`OpsCookTimes`): kitchen-screen note, Download / Upload sheet, per item Cooking time switch + Minutes. `GET|POST /ops/tenants/<id>/cook-times/`, `GET …/cook-times.xlsx`, `PATCH …/cook-times/<item_id>/` (`catalog/ops_cook_times.py`, `IsPlatformSuperuser`), audited on the shop with the superadmin as actor (`record_audit`, not `audit_request`, whose tenant would be the platform's).
- [DECISION] Shop side: the sheet endpoints answer 403 `managed_by_support`; an item create / PATCH that would **change** `cooking_time` / `cook_minutes` is refused whole (403 `managed_by_support`), while the same value is dropped, so an older cached Admin page that sends both with every item save still saves names / prices. Item JSON keeps the fields read-only (KDS and Service speed unchanged).
- [CODE_FACT] Web (2026-10-29): `components/admin/OpsCookTimes.tsx` on the shop page's 4th tab `cook-times` (deep link `?tab=cook-times`). Switch = optimistic PATCH `{cooking_time}`, turned back + row error (with Ref) when refused; Minutes box only digits, Save appears when the value differs (`cookMinutesError` 1–180, blank → `null`), server field error shown under the row; "Learned 14 min (32 orders)" from `learnedLabel`. Sheet = the old `CookTimesSheet` drawer, now given `download` / `upload` props (ops calls in `lib/admin/cookTimes.ts`; the shop calls `setCookingTime` / `downloadCookTimesSheet` / `uploadCookTimesSheet` are gone); a wrong file shows `details.file`.
- [CODE_FACT] Admin → Menu: no Cook times sheet button, no Cooking time switch on cards, no Cooking time / Normal minutes in the item drawer. The item save body is built by `lib/admin/menuItemBody.ts` (`menuItemSaveBody`), which never has `cooking_time` / `cook_minutes`; `tests/unit/menuItemBody.test.ts` also guards the page source. Service speed texts now say MeelMate support sets cooking time / minutes (was "switch them in Menu").
- [WORKAROUND] `CookTimesSheet` steps were `display: grid` with loose inline text, so every `<strong>` / `<em>` became its own line, and its `sr-only` file label showed (Admin CSS has no global `.sr-only`). Step text is now wrapped in one `<span>` and the label is visible.

## 2026-10-29 — Service speed tab only when there is something to measure

- [DECISION] User asked what Service speed is for in a shop without the kitchen module, and picked: hide the tab when the shop has neither Tables (`tables.floor`) nor the Kitchen screen (`orders.kds`). Table time counts only orders on a table (Counter / Takeaway never), and kitchen time needs the cook's Ready tap, so a counter-only shop saw two empty halves. Tables but no Kitchen screen keeps the tab (table time from the first item added) with the "Needs the kitchen screen" note.
- [CODE_FACT] `app/admin/reports/page.tsx`: `speedOn = tablesOn || shop.has("orders.kds")` gates the tab, a picked `speed` falls back to `sales` when off (like `profit` without Stock), and the tab bar is not drawn when Sales is the only tab. API unchanged. Checked in the browser: democafe Sales · Profit per item · Service speed; `qbtest` (no tables, no kitchen) Sales only.

## 2026-10-30 — Faster bill printing: print app 1.2.2

- [CODE_FACT] Why a bill took ~2–4 s from the tap to paper: the print app asked the server for jobs every 2 s (a bill waited 0–2 s, 1 s on average for its turn), each round trip to the live API is 0.13–0.43 s (measured from the dev Mac), and the app sends a `printing` ack and waits for its answer before writing to the printer. Printer switched back on: the app checked it only every `printer_check_seconds` (30 s) and the POS pill re-read agents every 15 s, so "Printer offline" could stay up to ~45 s.
- [DECISION] (user picked 2 of the offered fixes) Poll every **1 s** (`DEFAULT_POLL_SECONDS`) and re-check an **offline** printer every **3 s** (`OFFLINE_CHECK_SECONDS`, back to 30 s once online; `printer_check_seconds: 0` still disables checks). POS printer pill re-reads every 3 s while amber (`printerPillPollMs`). Not picked for now: dropping the pre-print `printing` ack, POS → app instant wake on localhost, server long-poll. Server unchanged; it gets ~2× the poll requests per printer.
- [CODE_FACT] Apps before 1.2.2 wrote their default `poll_seconds: 2` into config.yaml on Connect (`set_connection` `setdefault`), so a new default alone would not reach Mazak / Nut.Mug: `_poll_seconds` loads a saved 2 (or 0 / missing) as 1 and keeps any other value; Connect no longer writes `poll_seconds`. Live check with a pretend LAN printer and an old config (`poll_seconds: 2`): log says `poll=1.0s`, printer stopped → offline at the 30 s check, started again → online after 3.0 s.
- [CODE_FACT] The doc's "status file older than 3 × poll_seconds + 10 s = hung" was stale: the watchdog is `STALE_STATUS_SECONDS = 90` (app_support.py), so a 1 s poll doesn't change it.

## 2026-10-30 — Edit items (one screen) + Manager PIN switch in Superadmin

- [DECISION] User asked for one button instead of "+ Add items" / "− Remove items": one screen that adds, lowers and removes whole items, with the manager PIN typed on that screen; and the PIN on/off in Superadmin. Picked (2026-10-30): Superadmin only (gone from shop Admin → Shop profile), **only the main switch** (no per-action ticks; switch on = every protected action asks), button "Edit items", reason chips kept.
- [CODE_FACT] `POST /orders/<id>/quick-edit/` (`orders/quick_edit.py`): `run_quick_add` then `run_quick_remove` in one transaction (both with `print_pre_bill: False`), then one pre-bill. Adds first, so new rows count as staying (swap every old item works). Approval `remove_bill_items` bound to bill + removed value, checked last, so a 403 also rolls back the adds. Two audit rows (`invoice.add_items`, `invoice.remove_items`). quick-add / quick-remove stay for older POS builds.
- [CODE_FACT] Counter edit mode (`app/pos/counter/page.tsx`, `EditTarget`, `editKeep`): bill rows on the slip get − / + / bin via `QuickReceipt.fixedEdit`; the reason chips + "Manager PIN" box sit above the tiles only when something comes off and `removeNeedsPin` (role not owner/manager and `manager_pin_required !== false`, from the menu bundle prefs). Save calls `requestManagerApproval` itself, then `postQuickEdit` inside `withManagerApproval` (keypad only if the server still asks). `RemoveItemsSheet` + `remove-items.css` deleted. Checked in the browser (democafe, cashier): wrong PIN refused and cleared, right PIN → total 200 → 147, one pre-bill, ADD-ON + CANCEL KOT, both audit rows with the approver.
- [CODE_FACT] On a 1366 × 768 counter the reason/PIN box squeezed the slip's rows to zero. Edit mode now: one-line band "Editing Token N" with Cancel (Esc), Fix on ticket under More, no shop name on the slip, chips in one sideways-scrolling row, reason + PIN side by side, lower tiles without icons (`.quick-cart.is-editing`). 2–3 bill rows stay in view; more scroll inside the slip.
- [CODE_FACT] Manager PIN: `Approval.pin_required` reads only `Tenant.manager_pin_required`; `manager_pin_skip` column kept but ignored (no migration), `Approval.CONFIGURABLE` / `clean_pin_skip` / `options.manager_pin_actions` removed. Shop PATCH with either field → 403 `managed_by_support`. Superadmin `GET|PATCH /ops/tenants/<id>/manager-pin/` → `{manager_pin_required, managers_with_pin}`, audited `tenant.settings.update`; web `OpsManagerPin` tab warns when the switch is on and no owner/manager has a PIN. Shops that had unticked actions are asked again for those.
- [WORKAROUND] Browser check while four other sessions were busy: the shared :3001 dev server hung and :8020 / :3005 belonged to another session, so this check used its own API copy on :8027 (extra CORS origin from a settings module mounted from the scratchpad into `/extra`, `PYTHONPATH=/extra`, nothing written into `backend/`) and web on :3007. The main API's gunicorn `--reload` once loaded `urls.py` before `ops_views.py` was saved and kept failing (500 `AttributeError`) until a `touch` of both files.

## 2026-10-30 — Admin menu clicks: remembered lists, grey rows, early page code

- [CODE_FACT] Why an Admin menu click felt like a full reload, although the header / sidebar / title already stay (`WorkbenchLayout`, 2026-10-19): the middle went blank twice (`loading.tsx` while page code arrived, then the page empty, often "No tables yet", while its `load` asked the API), and every visit re-asked the API from zero. On the dev Mac `next dev` also compiles each page on its first click (7.3 s for `/admin/login`); live answers page code in 0.2–0.5 s (`x-nextjs-cache: HIT`, prerendered), so the API reads were the real wait there.
- [DECISION] (user picked 1 + 2 + 3; conditions passed on by the coordinating session) `api(path, { remember: true })` (`lib/admin/rememberedGets.ts`): memory-only stale-while-revalidate per surface + headers (slug / branch / token) + path; always re-asks the server unless < 3 s old, drops copies > 5 min, `useRememberedRefresh(load)` re-runs the page's load when the quiet refresh differs. Any admin write (non-GET, `apiUpload`) forgets everything before and after, and sign-out forgets. Money lists (bills, payments, shifts / cash, day close, reports, dashboard) never use it. `AdminListSkeleton` grey rows replace the list / empty state until the first load is done. `usePrefetchNavPages` prefetches every sidebar page's code at idle (page code only, never API data: 1-vCPU droplet). Contract: `docs/v2/types/admin-speed.md`.
- [WORKAROUND] Not converted yet because other sessions had uncommitted edits to them: Staff, Audit, Shop profile, Superadmin shop page; Superadmin Biometric reads through `lib/opsBiometric.ts` (already shows "Loading…", no false empty state).

## 2026-10-30 — Reports you can read: fact cards, money bars, staff cards

- [DECISION] Owner (screenshot of Mazak's Best sellers / Slow items / Staff): "understand the value more rather than just a table". Why the tables said little: numbers had no yardstick (no % of sales), best sellers were ranked by plates (`order_by("-quantity")`, so Lime juice ₹125 sat above Chicken madhooth Full ₹1,280), 7 of 10 slow rows were "0 · ₹0.00", and Staff had 10 columns with Tips / UPI / Card ₹0 for everyone. Three designs drawn with Mazak's numbers (https://claude.ai/artifact/DFWpALq9V6DGqjxpkqGmRP); picked **B, fact cards**, with sizes kept as **separate rows** (not joined into one dish) and money columns that are ₹0 for the whole shop **hidden**.
- [CODE_FACT] API (additive, `reporting.md`): `top_items_by_revenue`, `items_sold` {quantity, revenue}, `unsold_items_count`. `top_items` + `top_items_by_revenue` come from one unsliced `GROUP BY name_snapshot` sorted twice in Python (top_items ties now by name, was undefined); `items_sold` / `unsold_items_count` come from the two slow-items queries (`_slow_items` now returns a dict spread into the report). Same query count. Tests `reporting/tests/test_report_cards.py`.
- [CODE_FACT] Web: `ItemInsights` (replaces `ItemRankTables`) = Star dish (top by money, % of `items_sold.revenue`, "most ordered" when that is another row) · Many plates, little money (`manyPlatesLittleMoney`: up to 3 of `top_items` with plate share ≥ 5 % and ≥ 2× money share; hidden when none) · Not selling (`unsold_items_count`); Best sellers by money as bars; Slow items = "Sold nothing (N)" chips + "Sold only a little" + "check Last 7 days" under 7 days. `StaffSalesPanel` = one card per person (sales + share bar, bills, avg bill with "best", orders + cancelled, tips only when the shop had tips, money per method in use, "₹X more / less than own sales") + Money check (sales vs money taken in, ✓ or "Differs by"). Money with `formatMenuMoney` (₹1,280, ₹392.50). CSV unchanged.
- [WORKAROUND] Browser check from worktree `../meelmate-report-insights`: API container on :8040 (CORS via `rpt_settings.py` mounted at `/extra`, `PYTHONPATH=/extra`), web on :3040 from a temporary `.claude/launch.json` entry; democafe as e2e_mgr, Last 30 days, 1440 px and 375 px (no sideways scroll; bars drop under the name). `manage.py test --parallel 4` died with "cannot pickle 'traceback' object" (the runner, not a test): the same suite run serially passed, 1393 tests in ~15 min.

## 2026-10-30 — Admin → Staff: edit sign-in name and role, new password icon

- [CODE_FACT] Why a staff name could not be edited: the card had only on/off and Set password, and the API had no edit route. The name on the card is the sign-in name (`User.login_name`, lowercase, no spaces) that staff type at POS/KDS; there is no separate display name.
- [DECISION] (user picked) Edit renames the **sign-in name** (no new display-name field) and can change the **role**. `PATCH /staff/<id>/` `{ username?, role? }`, same rules as create/set password (owner protected, only owner edits or makes managers, no self-edit, Kitchen only with the Kitchen screen). A rename keeps `User.username = "{slug}__{login_name}"` in step and keeps the person signed in; a role change signs them out everywhere so the next sign-in gets the new screens. Audit `staff.update` with before / after. Printed bills keep the old name (snapshot); reports read the name live, so they show the new one.
- [DECISION] (user picked) Card buttons: on/off · Edit (pencil → drawer) · Set password with a new `password` icon (input box with **). The bent `key` icon is gone; superadmin keeps its `resetPassword` lock icon.

## 2026-10-30 — Bill rows: size short names, Qty on the item's row, BILL AMOUNT, waiter name

- [CODE_FACT] Why "(QUARTER)" printed under the item: the server freezes the line name as `"Chicken Biriyani (Quarter)"` (`orders.services.add_order_line`), and the 80 mm name column is 22 letters (`render._item_lines` wraps at 21), so 26 letters wrapped the bracket onto its own row. Why the quantity was below the item: 58 mm had only Item / Amount columns, so the agent printed `2 x 160` on a second row; 80 mm already had a Qty column.
- [DECISION] (user, 00:15–00:30 IST) Size short names on bills only: owner's **Short name** box per size in Admin → Menu (`MenuItemVariant.short_name`, ≤ 6, catalog 0013); blank → first letter in capitals; a name not starting with a letter (`250ml`) keeps the full name. `billing.receipt.bill_line_name` rewrites only a snapshot that still ends with ` (<size name>)`; today's short name (not frozen); KOT / KOT move / credit notes keep `name_snapshot`. Old print apps get it too (it is in `lines[].name`).
- [DECISION] (user) Heading row `Item  Qty  Rate  Amount` on both looks ("Particulars" gone); 58 mm drops Rate (`Item  Qty  Amount`) so names keep ~20 letters and qty sits on the item's row. Total stays double size but says **BILL AMOUNT** on both looks; on 58 mm its label is double size too.
- [DECISION] (user) Waiter name on bills: superadmin switch `Tenant.bill_waiter_name` (core 0033, default off) on the Bill look card; prints only when the order's `taken_by` has role `waiter`. `User` has no first / full name, so `waiter_name` = `login_name` with a capital first letter ("raju" → "Raju"), ≤ 24 chars. Khamang `WAITER    Raju` row under BILL NO / TABLE, Classic `Waiter: Raju` after the table / date row.
- [CODE_FACT] Agent 1.2.3 58 mm columns: Qty one wider and Amount two wider than their widest value; the first cut had one space (`1 310.00`), which can read as 1310.00 on paper. Picture page from the real renderer: `docs/v2/design/bill-rows-design.html` (before = 1.2.2, after = 1.2.3).
- [WORKAROUND] Built in worktree `../meelmate-billprint` while other sessions had uncommitted work in the main folder; rebase hit only `audit.md` (quick-edit rows vs the new `short_name` audit field).
## 2026-10-30 — Dashboard Open orders and Voids tiles open Admin pages
- [CODE_FACT] The shop dashboard's **Open orders** tile linked to `/pos/login` (the owner landed on the POS sign-in) and **Voids today** had no link. Admin had no open-orders list; every void was already in the audit log, but under two families (`order.*`, `invoice.remove_items`), and the Audit page ignored filters in the link.
- [CODE_FACT] `voids_count` counted OrderLines with status void (by `updated_at`). A part removal (Counter 3 tea → 2, or a fired line cut with approval) only lowers the quantity, so it never counted, though its audit row exists.
- [DECISION] (user picked) Open orders → new read-only **Admin → Open orders** (`/admin/open-orders`, `GET /reporting/open-orders/`, follows POS billing; same queryset as the tile: `orders.selectors.active_orders_with_items`). Voids → Audit log `?group=voids&from=<today>&to=<today>`, plain tile when Audit log is off (`reports.audit`). One void = one audit row of `apps/audit/groups.py VOID_ACTIONS` (`order.line.void`, `order.cancel`, `order.line.quantity_decrease`, `invoice.remove_items`); the day report counts those rows (`reporting/voids.py`), so tile, Reports and the log agree. Day close keeps its own "Voided lines" count.
- [CODE_FACT] Order names follow the POS (`openTicketTitle`): `table_label` holds "Counter" / "Takeaway" for non-table orders, so "Table <label>" would read "Table Counter". Checked on local democafe: October voids report 15 = audit "Voids" 15 rows; open orders tile 8 = list 8.
## 2026-10-30 — Superadmin Reset for go-live
- [CODE_FACT] Every prod shop was blocked from Superadmin **Delete shop**: meelmate / danvelo hold MeelMate staff logins (`shop_has_platform_staff`), and bigdaycafe, codesap-cafe, nutmug, mazak each closed bills (`shop_has_bills`). **Clear data** only hides menu / staff / tables etc. and never touches bills, so a shop that billed while being set up had no way to start clean. Django admin is no answer either: 17 of 59 models aren't registered and 32 `PROTECT` links make table-by-table deletes stall half way.
- [CODE_FACT] On prod the staff tenant is `danvelo`, not `platform`: `ensure_platform_tenant` takes the first of `PLATFORM_SLUGS = ("platform", "danvelo")`, so `bootstrap_ops_admin --username minhaj` made `danvelo__minhaj` (Django admin login = full `username`). The command still prints `tenant=platform`.
- [DECISION] (user) Reset in place instead of delete + re-create: a new shop gets a new id, so the installed print app's token (and bill look, printers, profile) would have to be redone. Trial shops only; menu, prices and settings stay; staff logins go only when ticked (Mazak: yes).
- [DECISION] `DocumentSequence` rows are kept and set to `next_value = 1` rather than deleted: the oldest row of a branch fixes its series letters (`fiscal.numbering._series_for_branch`). The new sequence would seed from `_max_issued_value`, which is 0 once the bills are gone, so deleting would also work, but keeping the rows is the smaller change.
- [CODE_FACT] Checked on a local throwaway trial shop through Superadmin: 4 bills, 5 orders, 8 print jobs, 2 staff logins → all 0, then the Delete shop panel only asked to suspend first. Full backend suite 1432 OK.
- [WORKAROUND] Built in worktree `../meelmate-shop-reset` (API :8032 via a settings module in the scratchpad adding the :3012 origin, web :3012) while other sessions used the main folder and :3005 / :8020.
- [CODE_FACT] (later, same day) `bootstrap_ops_admin` now prints the tenant it really used (`tenant.slug`, was the constant `PLATFORM_SLUG`) and the Django admin username (`user.username`, e.g. `danvelo__minhaj`), so the next ops login isn't tried as `platform__…`.
## 2026-10-30 — Plain audit rows + Superadmin Activity
- [CODE_FACT] Why the owner saw ids and JSON: the Admin page translated a fixed list of payload keys (`SUMMARY_KEYS` in `admin/audit/page.tsx`) and skipped the rest, so `total_before` / `total_after` / `removed_value` / `was_status` of a removal (Mazak: ₹500 → ₹260, not cooked yet) only showed inside the Raw box; the removal payload has no bill number or table, only ids.
- [CODE_FACT] The log is written whether the shop's `reports.audit` switch is on or off (the switch only hides the page), so a cross-shop Superadmin view needed no backfill.
- [DECISION] (user) Design **C, Needs a look first** (`docs/v2/design/activity-log-designs.html`); shop Admin gets plain sentences with no Raw; new logs for staff sign-ins / sign-outs and orders & KOT (hidden from "All", own tab).
- [DECISION] Sentences are built on the server (one registry for both pages); money stays a `{m:<amount>}` token the client formats with `currency_code`, so no currency symbol on the server.
- [DECISION] A removal's red money is what the bill lost (total after − before, tax included), not `removed_value` (the items' value before tax): local democafe read "−₹100" next to "₹252 → ₹147".
- [CODE_FACT] A deleted shop's older rows keep no tenant (`SET_NULL`): they now carry a "Deleted shop" tag; only `ops.*` rows count as platform rows (`shop: null`).
- [CODE_FACT] `new_device` is true only when the person has an earlier `auth.login` row and none with this device label, so the first logged sign-in after the release is never flagged. Device labels are "Windows · Chrome"-style, not hardware ids.
- [WORKAROUND] Built in worktree `../meelmate-activity` (API :8020 on a copy of the local DB through a scratchpad settings module adding the :3005 origin, web :3005) while other sessions used the main folder. Checked: Superadmin Activity on the copy (1470 rows in October, 23 needs-a-look, ~80 ms per API call), the shop Audit log as democafe owner, a real order + send-kitchen writing `order.create` and `order.kot`, 375 px with no sideways scroll.
## 2026-10-30 — Reset for go-live also clears the shop's audit log
- [CODE_FACT] Why Mazak's "Voids today" still showed after Reset for go-live: since 475383c the tile counts audit rows (`apps/reporting/voids.py`, `VOID_ACTIONS`), and the reset (9a0112f) deleted bills and orders but kept every audit row (`AuditLog.tenant` is SET_NULL, so it is outside `delete_order()` / `WIPED` / `KEPT`). Before 475383c the tile counted void `OrderLine`s, which the reset did delete.
- [CODE_FACT] A void can't be deleted on its own: it is an audit row, and the log has no delete anywhere (API is GET-only, Django admin read-only), so a cashier can't void a paid item and then hide the void.
- [DECISION] (user) Reset also deletes the shop's audit rows, except `tenant.reset` rows (written after the delete, so the new log starts with "Shop reset"). Panel line `audit_log` "Audit log rows"; payload `deleted["audit.AuditLog"]`.
- [DECISION] Shops reset earlier (mazak) get a one-off `manage.py clear_log_before_reset <slug> [--yes]`: only rows from before the latest reset go, never bills or anything after it (running the reset again would wipe their real go-live bills). Audited `tenant.reset.log_cleared`.
## 2026-10-30 — Printer offline: the Counter stamp tells the truth, slips fail in 5 s, print app 1.2.4
- [CODE_FACT] Why Mazak's Counter said PRINTED with the printer off: the Counter drew the stamp from the tap (`snapshot.printedAt = Date.now()`, `stamp="Printed"`), never from the print job. The job itself failed: the Mac print app (agent `food-chow`, rfcomm Bluetooth) took it at 14:16:43 and acked `failed` at 14:17:07 ("Bluetooth connect … failed (0xe00002d6)"). The Ticket page already followed the slip (`lib/pos/preBillSlip.ts`); the Counter did not.
- [CODE_FACT] Why it took 24 s: `openConnection()` blocks ~16 s on a switched-off printer (macOS page timeout, `0xe00002d6` = timeout), then `connect_seconds` waits 8 s more. The printer check does the same 16 s + 5 s, so the agent loop froze ~21 s per check (server log: 23 s poll gaps). Windows / USB / LAN checks take ≤ 3 s.
- [DECISION] (user) Slip timeout 15 → **5 s** for every shop still on 15 (`core.0034`); a slip no app took by then fails and never prints late; the cashier reprints. Claimed-job grace stays 120 s (the app answers itself; failing a slip in its hands invites a second print).
- [DECISION] (user) Counter stamp follows the slip: grey SENDING… → red PRINTED, or amber NOT PRINTED with a short reason (`slipFailShort`: No print app / Printer offline / Print failed) and "tap Reprint" in the band. Nothing blocks payment. Job id from new `meta.pre_bill_job_id` on quick-sale `bill` and quick-edit, and Reprint's `print_job_id`.
- [DECISION] (user) Print app 1.2.4: a job while the printer is `offline` fails at once without touching the printer (`offline_job_error`); offline re-check every 2 s (was 3), online every 15 s (was 30; a saved 30 loads as 15, Connect no longer writes it).
- [DECISION] (user) Deferred until a printer is at hand: the shorter Mac Bluetooth page timeout and the printer check on its own thread (only Mac + Bluetooth freezes; memory `mac-bluetooth-page-timeout-todo`).
- [CODE_FACT] Auto-start already exists: Mac LaunchAgent `com.meelmate.print` (RunAtLoad, KeepAlive on crash) and Windows HKCU Run key, both set after Connect. The POS is an installable PWA (`app/manifest.ts`, start `/pos`); opening it at sign-in is the browser's own setting (Chrome `chrome://apps` → "Start app when you sign in").
- [WORKAROUND] Checked on local democafe (printers on, no app): SENDING… then NOT PRINTED · NO PRINT APP. The browser pane was hidden, which pauses `usePolling`, so the flip came when the tab was shown; real counters keep the tab visible.

## 2026-10-30 — Same print stamp on Counter and ticket, reason in the pill's words

- [DECISION] (user) Counter and ticket show the pre-bill slip the same way: a stamp on the bill picture, grey PRINTING… (Please wait) → red PRINTED (Not paid) or amber NOT PRINTED (reason); no pop-up on either screen. One helper `preBillStamp()` (`lib/pos/preBillSlip.ts`); `TicketReceipt` takes the `sending` / `failed` tones; ticket band "not printed — tap Print bill" with an amber outline, tile "Printing…". Mazak had SENDING… · NOT PAID on Counter and a red "Bill not printed — Timed out after 5s waiting for printer" pop-up on the same bill's ticket.
- [CODE_FACT] One problem had three names: pill "Printer offline" (app running, printer unreachable), Counter stamp "No print app" (`slipFailShort` mapped every "Timed out" to it), ticket pop-up "Timed out after 5s waiting for printer". The app was running but did not take the job in 5 s.
- [DECISION] (user) The reason matches the pill. `expire_stale_print_jobs` adds `timeout_reason()` in brackets (pill rule over apps that print: `(no print app)` / `(print app offline)` / `(printer offline[: error])`, nothing when the apps look fine); the stamp maps a bare timeout or "No reply from print agent" to "No answer", never "No print app".
- [WORKAROUND] Checked on local democafe with a pretend app row (running, printer offline, `last_seen` in the future, deleted afterwards): Counter and ticket both PRINTING… → NOT PRINTED · PRINTER OFFLINE after ~6 s, no bill pop-up.

## 2026-10-30 — Next bill straight from a paid Counter / Takeaway ticket

- [CODE_FACT] Mazak (mazak.meelmate.in, Token 4 on `/pos/ticket/<id>`): after Cash on a Counter order opened as a ticket, the screen stayed on the paid bill and the whole menu faded (`canAdd = !!order && !closed`), so the next customer needed a tap on the strip's Counter first. On Quick bill itself a menu tap after Cash already starts the next bill.
- [DECISION] (user, "fix it 1") A paid ticket with **no table** (Counter / Takeaway) and a billing role keeps the menu live (`nextOnCounter`, `menuLive`): a tap or Enter in search opens `/pos/counter?add=<menu item id>` and Quick bill adds that item as its own tap would (sizes / options → its sheet). **New bill** (Esc; phone dock) opens Quick bill empty. The paid message says "tap an item for the next bill". A paid **table** keeps the faded menu so a waiter's tap never starts a Counter bill by mistake.
- [WORKAROUND] `useEffectEvent` type-checks (`@types/react` 19.3) but Next 15's bundled React has no such export: the Counter page crashed with "useEffectEvent is not a function" in the browser. The `?add=` effect reads the latest `addItem` through a ref instead (the `useShortcuts` pattern).
- [CODE_FACT] Checked on local democafe (:3001): Open as ticket → Cash → tap Tender coconut → Counter with it ×1 (URL cleaned); Lime soda → its size sheet on Counter; Esc → empty Counter; paid Table T2 still faded with no New bill; 375 px dock shows New bill, no sideways scroll.

## 2026-10-30 — Reports: Sales by hour no longer zooms to giant size

- [CODE_FACT] Mazak (mazak.meelmate.in/admin/reports, bills only at 4 pm and 5 pm): the Sales by hour chart showed a huge "₹0", "4pm", "5pm" and two giant blocks. The SVG's viewBox was as wide as its hours (`56 + hours × 34 + 8` = 132 for 2 hours) while CSS stretched it to `width: 100%` (~1,600 px), so everything zoomed ~12× (11 px text → ~130 px, 180 px chart → ~2,200 px). Every shop had some zoom (24 hours ≈ 1.8×).
- [DECISION] (user, "fix it, option 1 with at least 6 hours") The chart measures its box (`useBoxWidth`, ResizeObserver) and is drawn 1:1 at that width: hour slot = free width / hours (min 28 px, then the chart scrolls sideways), bar = 65 % of the slot up to 24 px, text 11 px, height 180 px; the hover pop-up is placed in px. `activeHours(rows, minHours = 6)` widens a short day with quiet hours, later side first, inside 0–23 (4–5 pm → 2–7 pm).
- [CODE_FACT] Checked on local democafe (:3001): Today (one bill at 5 pm) → 3–8 pm, chart 1242 px wide in a 1242 px box at 1600 px viewport, labels 11 px, bar 24 px, pop-up over the bar; Last month → all 24 hours labelled; 375 px phone → chart 736 px scrolls inside its panel, page has no sideways scroll.

## 2026-10-30 — Printed bill: tap to edit, no band, and Edit items on the ticket

- [CODE_FACT] Owner test (local democafe, 1366 × 768): on Counter, Edit items worked (add ₹53 → ₹95, take off ₹95 → ₹53, Unpaid moved by the same amount) but only through the small **Edit items** button in the amber "TOKEN 6 · WAITING FOR PAYMENT" band; a tap on the bill did nothing. The band was 83 px of the 609 px panel (3 lines: capitals wrap), so about 5 rows showed. On the ticket (table or a strip token) the printed bill was the older card (`TicketReceipt` with "In kitchen · On bill" rows, Sub total / CGST / SGST / Grand total / Paid ₹0 / Due, a "Bill open · printed · due" band) with no Edit items at all: rows on a bill can't be lowered (`canVoid … && !onBill`) and a menu tap added the dish to the order, not the bill — T2 showed the coconut on the slip while Grand total / Cash said ₹42 and the strip ₹95, so Cash took ₹42 and the coconut waited for a second bill.
- [CODE_FACT] `POST /orders/<id>/quick-edit/` (and quick-add / quick-remove) has no Counter-only check: it works on any order with one open bill, so the ticket fix is web-only.
- [DECISION] (user picks: tap bill = edit, menu tap on a printed ticket adds to the same bill, no band) No band on either screen: the slip's meta row and stamp already say token / time / print state; the printed bill gets its own **Edit items** button and a tap anywhere opens it; Edit items' slip top line says Editing + Cancel (Esc). The ticket gets the same Edit items through a shared hook `lib/pos/billEdit.ts` (`useBillEdit`: keep map, reason, PIN, estimate, `save` → `quick-edit`) and `BillEditFields`; Counter now uses them too. A menu tap on an editable printed ticket bill opens Edit items with that dish. Ticket open bill: Counter's short totals (`BillSummary compact`), rows on the bill without their kitchen line, header sub on one line; a Counter token's ticket says EAT HERE.
- [WORKAROUND] `.qr-slip` is a flex column: on a short panel (a Counter token's 3-line ticket header) the `overflow: hidden` shop line shrank to 1 px and the Edit items button then covered the meta row. The shop line keeps `flex-shrink: 0` on an openable bill, and on phones it moves left beside the button instead of being cut to "DEMO…".
- [CODE_FACT] Checked on local democafe (:3001, worktree build): Counter print → tap bill → Editing; −1 Lime soda + 1 Large in one save (₹84 → ₹100, Unpaid +₹16); T2 ticket: tap row → Editing, menu tap adds, F4 → "Bill updated" + ADD-ON KOT; bin + reason + Save only → ₹42 with UPDATED · NOT PAID; menu tap → Cash F8 → paid ₹84, bill closed, table free; #5 token ticket says EAT HERE, header one line; 375 px: no sideways scroll. Ada pradhaman could not be added (democafe coconut stock 0.5) — test data, not a bug.

## 2026-10-30 — Superadmin switch: hide ★ Top sellers on a shop's POS

- [CODE_FACT] Top sellers had no manual control: `GET /catalog/items/top/` = the 24 most-sold active items of 30 days, and Counter / the ticket open on the ★ chip once 4+ of them are on the menu, so a client's cashiers had to tap All or search for every other item.
- [DECISION] (user picks: hide ★ and open on All; own Superadmin → shop → **POS screen** tab; default on, off per shop) `Tenant.pos_top_sellers` (core.0035, `db_default` true), `GET|PATCH /ops/tenants/<id>/pos-screen/` (superadmin only, audited `tenant.settings.update`). Off → the top endpoint answers `[]`, so every client (web Counter, ticket, an older app) falls back to "fewer than 4 → no chip, open on All" with no web change; search keeps menu order.
- [WORKAROUND] The shared `meelmate-api-1` (gunicorn `--reload`, main folder mounted) picked up the new Tenant field before the migration ran; migrate the local DB at once after adding a field when working in the main folder, or every Tenant query fails for the other sessions.
- [CODE_FACT] Checked on local democafe (:3001): POS screen tab → Hide → Save → Counter opens on All, no ★ chip, device cache `[]`; Show → Save → ★ Top sellers (7) back and selected. A screen already open keeps its list until it next loads it (page open, or 5 min).

## 2026-10-30 — Paid line after Cash: one thin line, hides on the next item
- [CODE_FACT] Mazak's "Paid · ₹500 Cash / bill no · Token / No slip printed — tap Print…" strip took ~105 px above the next bill on Counter (4 stacked lines + 48 px Print / ✕) and stayed until ✕. "No slip printed" comes from the shop's `paid_bill_print` (on_request / skip_after_pre_bill), not the printer.
- [DECISION] (user picks: one thin line; keep the New bill · EAT HERE / TAKEAWAY row; keep Mazak's print setting) `LastSaleStrip` = one line "✓ Paid ₹500.00 Cash · Token 11 · Return ₹X [Print] [✕]", buttons 36 px (44 px on touch), bill number + no-slip note in the tooltip and sr-only text; `changeCart` clears `lastSale` on the first item of a new bill (not during Edit items; a printed pay-later bill leaves the panel as with Esc). Open orders' paid note uses the same CSS.
- [CODE_FACT] Checked on local democafe (:3001, 1280 wide): strip 48 px with Return wrapped under (panel 400 px), ~42 px without; first item tap → strip gone, bill full height; vitest 1119 passed, tsc / eslint clean.

## 2026-10-30 — Unpaid bill opens on the bill panel; a half-made bill is parked

- [CODE_FACT] Mazak (Counter → Unpaid ▾ → Token 6): the pick opened `SettleSheet`, a pop-up with only "Due ₹100" and Cash / UPI / Card — no items. The panel could draw only the bill printed on this screen (`lastSale.snapshot`, kept in memory at Print bill); `GET /billing/invoices/unpaid/` rows carry totals only, so an older bill had nothing to draw. Its rows were always one call away (`GET /billing/invoices/<id>/`, used by Edit items).
- [DECISION] (user picks: open in the right bill area; park the half-made bill) A pick loads the bill (`billEdit.loadOpenBill`) and sets `lastSale` with `opened` (the Unpaid row with fresh total / paid / due) and a snapshot from `billPicture` (the Edit items estimate, extracted: GST only when it comes to the bill's total), so the existing printed-bill panel shows it: meta "Token 6 · Eat here · 18:01 · 5 h 27 min", Paid / Due when part paid, stamp from the latest pre-bill job (no job → `pre_bill_printed_at`), Reprint / Cash / UPI, Card · Split pay · Cash given… · New bill · More (Open ticket, Show bill). `SettleSheet`, `settling` and the UnpaidBill split target are gone; `settle()` always pays the panel's bill, and a 409 `total_changed` reloads it on the panel.
- [DECISION] Parked bill = `ParkedBill` (cart, parcel, discount + approval token, sale key + sent flag, 409 total, cash given). It comes back through one effect when the panel is free (no Edit items, no printed bill, empty cart, not busy / opening), so paid, Esc / New bill, Bring back and a failed open all restore it the same way; a menu tap restores it first (`menuTapCart`) so the item joins it. Not kept over a reload (the cart never is).
- [WORKAROUND] Picking another bill while Edit items has unsaved changes is refused ("Save or cancel the changes on Token 7 first.") instead of dropping them; without changes Edit items just ends.
- [CODE_FACT] The printed-bill action row gained More (5 buttons): at 1366 px it was 372 px of labels in a 370 px row, so More wrapped alone onto a second line; gap 0.3 → 0.25 rem and button padding 0.35 → 0.3 rem fit it.
- [CODE_FACT] Checked on local democafe (worktree web :3011 + own API container :8031): Print bill Token 9 → Esc → Masala dosa → Unpaid → Token 9 on the panel with "New bill parked · 1 item · ₹95.00"; Cash → "✓ Token 9 · Counter paid ₹84.00 Cash", Unpaid 18 → 17, dosa back; Token 7 → Bring back (stays unpaid); Token 7 + Lime soda tap → dosa + lime soda ₹137; tap bill → Editing (Bring back greyed) → Cancel → Token 7 → Esc → dosa back; ticket Unpaid → Token 6 → Counter panel, no pop-up; 375 px: meta one line, no sideways scroll. vitest 1122 passed, tsc / eslint clean.

## 2026-10-31 — Superadmin full demo: 90 days of activity on a trial shop, and its clear
- [DECISION] (user picks 2026-10-30: fill data for every module but keep the switches; trial shops only; 90 days; Clear removes only what the demo added) Load demo = `seed_kerala_cafe(all_modules=True)` + `demo_activity.load_demo_activity`: bills, orders, voids, credit notes, cash days + Z reports, stock / purchase orders / transfers, reservations, clock-ins, audit rows, live tables + kitchen tickets + an unpaid bill. Clear demo deletes the demo rows, rewinds the bill counters if untouched, then hides the setup. ops-admin.md § Full demo.
- [CODE_FACT] Demo rows are marked by their id (`d3e0d3e0-d3e0-…` range), not a column: `pk__range` / FK `__gte`/`__lte` finds them in every model without a migration per table; Django has no `range` lookup on a ForeignKey. `provisional_number()` uses the id's first 12 hex, so demo open bills take the last 12 (all demo ids share the first 12).
- [CODE_FACT] `bulk_create` stamps `auto_now(_add)` fields; `_given_times` switches them off while the demo rows are written (sync workers: one request per process). Bills are priced with `pricing.price_bill` on unsaved rows (the open-orders preview path), so totals / GST match real bills; tests check Σ payments = total, gapless numbers, stock `qty_after` chain = `qty_on_hand`, Z expected cash.
- [CODE_FACT] Local timing: 90 days on democafe copy = 2,211 bills, 9,398 stock moves, 4,690 audit rows in ~10 s request (~7 s work: save 2.7 s, Z reports 1.9 s, pricing 1.3 s). democafe's own 111 bills stayed through Clear; its bill counter went back to 86.

## 2026-10-31 — Active shop lost "10d trial left"; yearly plan dates in Superadmin
- [CODE_FACT] Mazak made Active still showed "10d trial left": the status change saved only `status`, `trial_ends_at` stayed, and every card printed `days_left` from that date without looking at the status (All shops, Overview, shop header, owner's dashboard + setup panel). No lock risk: `lifecycle.tenant_access` and `expire_trials` act on `status=trial` only.
- [DECISION] (user picks: warn only, no lock; "Paid +1 year" button from the old due date + a date box; owner doesn't see it) `Tenant.active_since` / `paid_until` (core.0037). Made active → trial date cleared, first activation sets today / today + 1 year (shop-local day); re-activation keeps the due date. `days_left` / `trial_days` only on trial shops; `payment_due_in_days` in the ops row. Audit `tenant.subscription.renew` / `.update`.
- [DECISION] Renew sends `paid_until_was` (the date the page showed) and the server refuses a mismatch, so a double click or a second tab can't add two years. `trial_days` on an active shop is ignored (older web builds re-send it on every Save, which would have put a trial date back).
- [CODE_FACT] core.0037 backfills from the latest `tenant.status.update` → `active` audit row (its shop-local day), so prod mazak gets its real activation day; active shops without such a row stay empty and their card says "Set next payment date".
- [CODE_FACT] Checked on a copy of the local DB (worktree API :8022, web :3006): qbtest trial → Status active → hint "ends the trial and sets the next payment to 31 Oct 2027" → header "active · Next payment 31 Oct 2027", trial line gone; Paid +1 year → 31 Oct 2028; date 12 Nov 2026 → amber "Payment due in 12d" on its card, Overview "Payments due ≤ 30 days: 1"; Modules tab has no Trial days box. Backend 1504 tests OK, web vitest 1130 / tsc / eslint clean.

## 2026-10-31 — Droplet load: print-poll shortcut, light health checks, beat inside the worker
- [CODE_FACT] Read-only check 2026-10-30 19:08 UTC (meelmate-audit): 1 CPU / 961 MB, 1.06 GB swap, bursts of 10 MB/s swap-in at 0% idle. dockerd ~240 MB RAM + ~270 MB swap after 51 days up; Step Up, Gandhi quiz, gitlab-runner and snapcall ~200 MB together, mostly swapped out; `celery inspect ping` health check took 2.7-5.5 s every 60 s; ~1,900 health-check processes an hour (db + redis every 5 s). The live worker already ran `--concurrency 1` (.env.prod).
- [DECISION] (user 2026-10-31: no budget to resize; MeelMate only on the droplet; Redis "nothing new" answer for print polls) Fix the load in software. Side apps are to be deleted by the user (root); gitlab-runner stays (it runs every deploy).
- [CODE_FACT] Print app 1.2.2+ polls `/print-jobs/` every 1 s (`python-requests`, e.g. agent `quick-bill`), and a full poll is ~10 queries with 3 writes. Poll shortcut (print-jobs.md § Poll shortcut): per-shop stamp in the cache, changed by a PrintJob `post_save` with status pending (and again on commit); a full poll that leaves the shop with no pending job marks it idle at the stamp read first; idle == stamp and a full poll by the same `agent_id` < 15 s ago → `[]` with 3 queries (middleware tenant + branch, token), no writes. Routing cannot matter while nothing is pending; the 15 s recheck keeps `last_poll_at` inside the 45 s online window. Queryset `.update()` to pending must call `bump_poll_stamp` (no signal).
- [CODE_FACT] Health checks (docker-compose.prod.yml): db / redis 5 s → 30 s, api python → curl 30 s, web node fetch → busybox `wget /favicon.ico` 60 s, worker `celery inspect ping` → `config/celery.py` `WorkerAliveFile` bootstep (worker timer touches `/tmp/celery-worker-alive` every 30 s; check = `find -mmin -2` + beat schedule file `-mmin -10`). `start_interval` (Compose >= 2.20.2; droplet has 2.40.3) keeps startup checks at 2-3 s.
- [CODE_FACT] Beat now runs inside the worker (`-B --schedule-filename /tmp/celerybeat-schedule`); the deploy's `up --remove-orphans` removes the old `beat` container. Measured locally: worker + separate beat 95 + 78 MB vs worker -B 150 MB (~25 MB saved, one container and one health check fewer); not the ~140 MB first guessed.
- [WORKAROUND] The first deploy with these changes recreates the db and redis containers (health-check config changed) at `up --wait db redis`: a few seconds without Postgres / Redis. Deploy at a quiet hour.

## 2026-10-31 — Rate column on 58 mm bills and on the POS bill panel

- [CODE_FACT] The phone app's bill screen shows Item / Qty / Rate / Amount. 80 mm bills (agent and `ReceiptView`) already did; 58 mm had dropped Rate on 2026-10-30 (agent 1.2.3) so names kept ~20 letters; the POS screen slips (`QuickReceipt`, `TicketReceipt`) showed `name ×qty amount` with no heading.
- [DECISION] (user picks: both the 58 mm bill and the screen slip; Rate column, names wrap) Agent **1.2.5**: 58 mm `Item  Qty  Rate  Amount`, Qty / Rate / Amount sized to the widest value (1 / 2 / 1 spaces before), the name gets the rest (~13 letters) and the rest of a long name goes on its own line(s) at the paper's width (`Chicken         3  160.00 480.00` / `  mandhi (Quarter)`). `ReceiptView` 58 mm shows Rate too (adjustment rows span 3 cells). Screen slips: sticky Item · Qty · Rate · Amount heading, Rate as a plain number, fixed column widths; Edit items keeps its own rows (no Rate). The app's bill screen keeps Rate on 58 mm.
- [CODE_FACT] Counter rows carry − qty + (~90 px), so at a 400 px panel (1366 px screen) a name gets ~65 px beside Rate and Amount: "Al Faham Mandi (Full)" took 4 lines. Table bill panel rows (× qty) keep ~120 px. Shops on agents before 1.2.5 keep printing 58 mm bills without Rate.
- [DECISION] (user picks option 2) Counter (`QuickReceipt`) has no Rate column: Item · Qty · Amount heading and a grey "@ 220.00" line under every name (qty 1 too); the table bill panel and paper keep the column. Grid columns come from one variable, `--qr-cols` (`.qr-slip--no-rate` drops the rate width).

## 2026-10-31 — Admin Orders: every order of the day as cards with insights

- [DECISION] (owner picks: one Orders page with two tabs; time taken + warnings + who/how + summary strip; tap = open the bill) Sidebar "Open orders" → **Orders** (`/admin/orders`): **All orders** (default, Today) and **Open now** (the old table). Cards come from a new `GET /reporting/orders/`, not `GET /orders/` (POS list: no dates, no insights, capped history).
- [CODE_FACT] Before this no admin page showed a cancelled or merged order after it left the floor: Open orders = only active orders (no dates), Bills & refunds = only bills. `GET /orders/` had status / token / taken_by filters but no date.
- [CODE_FACT] A printed pay-later bill keeps its order active (`finalize_order_if_fully_billed` waits for every bill to close), so "unpaid" = active + an open bill (its own `invoice` or a line's bill); "paid" = status `billed`.
- [CODE_FACT] `cancel_order` voids every line ("Order cancelled"), so `voided_items` on a cancelled order = all its lines; the card leaves the "N voided" tag out there and shows "Sent to kitchen, then cancelled" when a line was sent.
- [CODE_FACT] An order belongs to the period by `created_at` (Reports count bills by `closed_at`): a bill paid after midnight stays on the order's day, so Paid on Orders and Sales on Reports can differ at the edges.
- [CODE_FACT] Checked on a copy of the local DB (worktree API :8032 on `meelmate_ao`, web :3012) as democafe e2e_mgr: Today = empty state; Last 7 days = All 28 · Unpaid 7 · Paid 20 · Cancelled 1, Paid ₹1,150.00 / 20 orders, average ₹57.50, kitchen 7 min (SQL on the copy: 28 / 20 / 1 / 1150.00); T8 card "Paid · UPI + Cash" → `/admin/bills?bill=…` opens bill 2627-0074 (₹20 cash + ₹33 UPI); `/admin/open-orders` → Open now tab; 375 px: one column, no sideways scroll.

## 2026-10-31 — Promote an item (sell it today, less waste)
- [DECISION] (user picks: owner + manager switch it; Admin → Menu and the POS / app hold sheet; ends by itself at day end; waiter-wise count in Reports; no note, no target; badge + chip, approved mockup `docs/v2/design/promote-item-design.html`) A promoted dish gets an orange PROMOTED badge, orange edge and tint, and a Promoted chip (count) first in the chip row on Counter, the ticket and the phone app's Ticket screen. No price change; bills and KOTs never show it. Types `promote-item.md`.
- [DECISION] One `MenuItemPromotion` row per run (catalog.0014), not a flag on MenuItem: Reports need who sold how much while it was on, and a dish can be promoted, stopped and promoted again the same day. On = `stopped_at` null and `ends_at` (next 05:00 shop time, `cashdesk.DAY_CUTOFF_HOUR`) ahead, so reads never wait for the hourly `end_expired_promotions` beat (:07), which only closes rows + writes one `catalog.item.promote_end` audit row per shop. Partial unique index = one open row per dish; a toggle locks the item row.
- [CODE_FACT] Counter quick sales are orders too (`orders/quick_sale.py`), so counting `OrderLine` (not void, order not cancelled, `created_at` inside the run and the report period) per `Order.taken_by` covers waiters and the counter in one grouped query (`Case/When` tags each line with its run).
- [CODE_FACT] The design showed a mint "on the bill" ring from an old CSS rule; live Counter tiles use chili since 2026-10-28 (list rows still mint). Shipped: a promoted tile on the bill keeps the orange edge with the same ring as any other tile (chili tile / mint row), so one colour keeps one meaning.
- [CODE_FACT] The superadmin shop reset test (`test_every_shop_model_is_wiped_or_kept_once`) caught the new model: promotion history is activity, wiped with test bills (group `promotions`, ops-admin.md).
- [CODE_FACT] Web POS polls `GET /catalog/items/promoted/` every 60 s while visible (`lib/pos/promoted.ts`), its answer overrides the menu's `promotion` (menu cache is 60 s+); a manager's switch wins over a poll asked before it. The phone app has no poll: the menu reloads when a table opens / pull down, plus one timer that drops a run at its `ends_at`.
- [CODE_FACT] Checked on a copy of the local DB (worktree API :8031 on `meelmate_promote`, web :3011) as democafe: e2e_cash sees the chip + badge but no switch in the hold sheet (cashier POST → 403); e2e_mgr switches Dosa on from the Counter sheet ("since 2:25 pm · ends by itself at 5:00 am"), chip 1 → 2 on Counter and ticket T1, a promoted tile on the bill = orange edge + chili ring; Admin → Menu Promoted (2) filter, switch off → "Dosa is no longer promoted."; Reports box: Lime soda 6 (e2e_cash 4 · e2e_mgr 2) ON, Dosa stopped by e2e_mgr (manager) 0. Phone app: 107 jest tests, not run on a device (only the client's phone with live apps is connected).
- [WORKAROUND] Deleting the empty `backend/config/local_settings.py` placeholder while a worktree `runserver` container still bind-mounts it makes the autoreloader restart without local settings (DB → 127.0.0.1, connection refused). Delete it only after the container is stopped.

## 2026-10-31 — Recipe per dish: one form, edit, delete, live cost, audited
- [DECISION] (user picks after "is there any recipe link to menu thing": one form per dish with many ingredient rows, Edit opens the same form, Delete asks first, live dish cost + food cost %, every change in the audit log; who = same as the Stock page, i.e. `inventory.write` = owner / manager). Later, not now: Recipe button on the Menu page, add-on options taking stock, batch recipes, cleaning loss.
- [CODE_FACT] Before this a recipe link could only be added (`POST /inventory/recipe-components/`, `update_or_create`), one ingredient per drawer, never removed or audited, and it took `qty_per_sale` 0 or negative (a negative link would put stock back on every sale). Now `PUT|DELETE /inventory/recipes/<menu_item_id>/` (`inventory.services.save_recipe` / `delete_recipe`, menu item row locked), the POST needs ≥ 0.001 and writes `inventory.recipe.save` too.
- [CODE_FACT] Audit payload keeps lists under `added` / `removed` / `updated` / `lines`, not `before` / `after`: `describe._changes` reads `before` / `after` as dicts of changed fields, so a list there would break the shared helpers. Plain rows "Recipe changed" (set / changed with added · changed · removed note, "Recipe now" detail) and "Recipe removed" (Menu & stock tab).
- [CODE_FACT] Dish cost on the web (`lib/admin/recipes.ts`) rounds each row to 2 places half up (BigInt on the 1/10 000 money units) and adds the rows, so the rows shown add up to the total; % is against the size with recipe share 1 (first by sort), else `base_price`, as typed (GST not taken off). democafe's sized items all still have share 1 (the default), so their % is against the first size (e.g. Chicken Biryani Half ₹140) — and a Half sale already takes the whole recipe; the shop should set Half = 0.5 on Menu → sizes.
- [CODE_FACT] Checked on a copy of the local DB (worktree API :8032 on `meelmate_recipes`, web :3012) as democafe e2e_mgr: list 17 dishes with cost and %; Edit Chicken Biryani → add Coconut 0.5, remove Coconut oil, rice 0.2 → 0.25, live ₹78.75 · 56% of ₹140 (Half), Save → list updated; Delete Banana chips → confirm → gone; Audit log shows both rows in words; phone width: ingredient select on its own line, then qty · unit · cost · ✕.
## 2026-10-31 — Staff app attendance, requests and admin fixes (server)

Asked: waiters tapped the phone app's Floor "Clock in / On shift" pill by accident; some shops want staff to see their own attendance in the app, some don't; staff should ask for a missed or wrong shift to be fixed; the owner should add attendance for a person in Admin. Contract: `staff-shifts.md` § Staff app attendance, requests and admin fixes.

- [DECISION] Superadmin switch `Tenant.staff_app_attendance` (default off, core.0038) on the existing POS screen tab (`ops_pos_screen.SWITCHES`), not a new tab. The app is view only; staff changes go through `AttendanceRequest` (waiting → approved / rejected / cancelled), approved in Admin only.
- [DECISION] "Remove" hides a shift (`removed_at / removed_by / remove_reason`) through a filtered default manager (`StaffShiftManager`; `StaffShift.all_objects` sees all). Every existing reader — list, `/shifts/me/`, report, dashboard counts, module checks and the fingerprint toggle — leaves removed shifts out with no code change; the shop reset and cascades use `_base_manager`, so they still delete them.
- [DECISION] A zero-length shift (the biometric "Missed clock-out" auto-close, or in = out) never blocks a fix; one that starts inside the new times is hidden as "Replaced by fixed attendance", so fixing a missed clock-out is one add / approve. Editing a shift drops the auto-close note (its out time is real now).
- [CODE_FACT] New sources `admin` / `request`; `AttendanceDay.entries` (one row per shift with id, in, out, source, open, missed_out, edited) feeds Admin Edit / Remove and the app's remove pick. CSV punches `(Admin)` / `(Request)`, notes `Added by admin`, `Request`, `Edited`.
- [CODE_FACT] `remove_reason` has `db_default=""` so the old code still running during a deploy can insert shifts after the migration.
- [CODE_FACT] Route gate: the shift list, my-days, requests and the fixes open while either `staff.shifts` or `hr.biometric` is on (`module_gates._attendance_report`); clock-in / out / me stay `staff.shifts` only.
- [WORKAROUND] Built in worktree `../meelmate-attendance` (branch `staff-attendance` from origin/v2/foundation a430088); tests via `docker run … -e DJANGO_TEST_DB_NAME=test_mm_attendance -v <worktree>/backend:/app … meelmate-api manage.py test`. The waiter-rings work also added core 0038; when both shipped together (same day) its migration became core.0039_tenant_waiter_rings, after 0038_staff_attendance.
- [CODE_FACT] Web (same day): `lib/attendanceFix.ts` (API + texts + form checks), `ShiftFixDrawer` (add / change / remove, reason always), `AttendanceRequestsView` (Requests tab on Admin → Attendance and Admin → Staff shifts, badge from `meta.waiting`), `AttendanceDayRow` takes `fixes` so every row opens to its `entries` with Edit / Remove / + Add shift, Day view lists "Removed on this day" with Put back, `OpsPosScreen` saves only the switches that changed. `.att-input` caps inputs at 14rem — the request note overrides it.
- [CODE_FACT] Checked on a copy of the local DB (worktree API :8042 on `meelmate_att`, web :3042) as democafe e2e_mgr: e2e_kitchen's 30 Oct "Missed clock-out" → Edit out 4:00 PM → 9h 0m, Present, "edited"; waiter's remove request (21:11–21:12 double tap) approved → Requests 2 → 1, day ends 9:10 PM, shown under "Removed on this day (1)" with Put back; Superadmin → POS screen shows the new switch; 375 px: no sideways scroll. Backend 1556 tests (the two failures were the old gate assertion, updated, and `openpyxl` missing from the old API image), web vitest 1206 / tsc / eslint clean.
- [CODE_FACT] Phone app (meelmate-app worktree `../meelmate-app-attendance`, branch `staff-attendance`): Floor lost the Clock in / On shift pill and its 5-min `/shifts/me/` ask; Account shows `AttendanceCard` (today: headline, check in, last check out — kept while back in, from `entries`, since the report's `last_out` is null while a shift is open — worked so far, break, shifts; 7 days; Ask to fix; My requests with Cancel) and `RequestSheet` (add: day pills, 12 h time on the number pad with the colon added while typing + AM / PM; remove: tap a shift; preset reasons). `GET /shifts/my-days/` 404 / 403 / `enabled: false` → no card.
- [WORKAROUND] Phone check without touching the OPPO's live apps: shopDebug built as a separate app `in.meelmate.pos.atttest` (`-PshopCode=atttest -PreactNativeDevServerPort=8092`, worktree `.env` with `API_BASE_URL=http://localhost:8042/api/v1` + `SHOP_CODE=democafe`), Metro on :8092 (another session held :8081), `adb reverse` 8092 + 8042; real `npm ci` in the worktree so gradle doesn't build inside the main folder's node_modules. Checked as democafe e2e_cash: Floor without the pill; Account today / 7 days; add request for a missed clock-out → approved in Admin → the day turns Present 9 h 2 m and the request Approved; remove request → Cancel; switch off → no card. 103 jest tests.
## 2026-10-31 — Waiter rings: timed reminders on the order taker's phone

- [DECISION] (owner's picks) Three rings set per shop by the superadmin (`Tenant.ring_{food,table,parcel}_{on,minutes}`, core.0039; all off, 15 / 20 / 20 min): `food` from the order's **last** send, `table` from Served, `parcel` (no table) from the last send and also on a billed takeaway. Only the taker (`Order.taken_by`) gets them; ring once, then the done button or +5 / +10 / +15. First slice rings only while the app is open (`GET /orders/rings/` every 60 s, 300 s while all are off); background rings will use the phone's own alarm, not push.
- [DECISION] Served is its own endpoint (`POST /orders/<id>/served/`, `billing.pos`, orders.write) instead of the KDS bump: `lines/<id>/status/` is gated on `orders.kds` + `kds.bump`, and most waiters' shops have no kitchen screen. It bumps every `preparing` / `ready` line to `served` (they leave the kitchen board) but does **not** set `ready_at`, so the waiter's tap time never enters kitchen time (service-speed.md).
- [CODE_FACT] Ring state lives on the order (orders.0017): `served_at`, `ring_quiet_until` (snooze; cleared by a send and by Served), `ring_closed_at` (Done; a ring due at or before it never comes back). A ring is identified by order + kind + `due_at`, so a new send or Served makes a new ring without a ring table. `_refresh_order_status_from_lines` also sets `served_at` when the kitchen screen serves every dish.
- [CODE_FACT] Quick bills never ring (`is_quick_bill`); orders older than 24 h are not looked at and a ring whose start is over 6 h old stops, so switching rings on does not wake old forgotten orders.
- [CODE_FACT] Built in worktree `../meelmate-waiter-rings` from origin/v2/foundation a430088 (the local `v2/foundation` was 6 commits behind). Tests: `test_waiter_rings.py` 14 + `test_ops_waiter_rings.py` 4; `apps.orders apps.audit apps.reporting` + module gate / plan module / POS screen suites 602 OK; `makemigrations --check` clean. Web `tsc` + eslint clean (worktree borrowed the main folder's `node_modules` through a temporary symlink).

## 2026-11-01 — New logo (plate monogram) and icons that match their words

Asked: "table icon need improve … match the wording … better logo". The owner turned down the first six logo drafts (bill M, banana leaf, cleaned grill badge, steam bowl, chef hat) and a WhatsApp BBQ badge of their own (wide badge with thin lines and words, unreadable at 16–64 px, says "grill restaurant", "MEEL MATE" in two words), and picked the plate monogram.

- [DECISION] Logo = fork · plate with a red M · knife; ink `#1F1D1A`, chilli red `#B23A2E`, cream `#F4EEE2`; name "MEELMATE" in IBM Plex Sans SemiBold spaced caps between two lines. Sources, PNG pack, `make_logo.py` (name outlined with fontTools from the fontsource woff2) and `render.sh` (Chrome headless + ImageMagick) in `docs/v2/design/logo/`; `preview.html` shows every use. The browser-tab icon is the plate + M only; the 16 px one has a pixel-drawn M (any smooth M blurred into an "H" at 16 px, and the pilot counter is a 1x Windows screen).
- [CODE_FACT] On dark grounds (POS top bar `#191c15`, KDS, the login story panel `#183e30`) the cream `meelmate-mark-dark.svg` is used, on light ones `meelmate-mark.svg` (`lib/{pos,admin,kds}/brand.ts`, `brand.logoOnDarkSrc` for `AdminLoginLayout`); the hub landing header shows `meelmate-logo-horizontal.svg` (name in the logo, so the text span is gone). `next/image` serves the `.svg` files as they are (no `/_next/image`). PWA / tab icons keep their file names (`web/public/icons/*`, `favicon.ico` now 16 + 32 + 48), so the manifest, layout and sw.js are unchanged. `pwa.md` § icons rewritten. The old PNG logos stay in `public/brand/` (nothing in `web/src` uses them).
- [DECISION] Icons (rows the owner picked, 1–16 + Day close): one picture = one meaning. New `AdminIcon` names `table`, `orders`, `branches`, `store`, `truck`, `cart`, `receipt`, `percent`, `history`, `user`, `printer`, `till`, `chef`, `inbox`, `sunset`. Tables / All tables / Occupied tables → table (was fork-and-spoon, and the POS button 4 boxes), Printer → printer (was a power button), Suppliers → truck (was Staff's people), Purchase orders → cart (was download), Bills & refunds → receipt (was copy), Tax / Tax today → percent (was sliders), Orders / Open orders → clipboard (was Menu's book), Branches → main + branches (was a chain link), Audit log → history (was Account's lock), Account → person, Shop profile / All shops / workspace chip / shop page → shop front, Open POS / POS → till, KDS → chef's hat, Enquiries → inbox, Superadmin Copy token → copy (was download), Day close → sun going down. Kept for later (owner's call): Shifts calendar, Setup tick, Hardware power button, POS Cash / UPI tile drawings.
- [CODE_FACT] Checked on :3001 (worktree `../meelmate-brand`, API :8000) as democafe owner / e2e_mgr / e2e_kitchen: every Admin menu item draws its new path, Tables page cards, Dashboard tiles and buttons, POS top bar (cream logo) and All tables, KDS board, signed-out KDS login (cream logo on green, chef hat), hub header at 1366 and 375 px; `tsc`, eslint, vitest 1223 green. The website's app screenshots (`public/brand/landing/*.jpg`) still show the old logo until they are retaken.

## 2026-11-01 — Item form: One price | Sizes (no made-up base price)

- [DECISION] The owner asked "if an item has variants, do I need a base price?" Today the form demanded Base price first and sizes came later in the Variants tab, but once an item has sizes the base price is used nowhere (order / bill take `variant.price`, POS tile shows the size range, public page lists sizes), so owners typed a made-up number that came back only if every size was deleted. The item drawer now asks **Price: One price | Sizes**; Sizes = rows of name + full price saved with the item. Option 1 of three offered (others: optional base price only, or a hint).
- [DECISION] New item with sizes and no `base_price` → base price = lowest size price (still a sensible price if all sizes go later). Edit never recalculates it: the recipe "% of menu price" falls back to `base_price` when no size has share 1, so an owner's own base price must not be overwritten.
- [CODE_FACT] `PATCH /catalog/items/<id>/` `variants` = the whole size list (`set_item_sizes`): removed sizes are switched off **before** adds, so a new row with a removed size's name brings that row back through `add_variant` (keeps its share and short name; the (item, name) unique constraint is case-sensitive and counts inactive rows). Kept rows only change price / order: names are fixed in the drawer (read-only box), rename stays in the Variants tab, which avoids rename clashes with inactive rows. Names are compared with `casefold`.
- [CODE_FACT] Audit snapshots store values as text: a removed size's `catalog.variant.update` row has `after.is_active == "False"`, not `False`.
- [CODE_FACT] Browser check on a copy of the local DB (worktree API :8051 on `meelmate_sizes`, web :3051, democafe e2e_mgr; the copy's democafe trial had ended → 403 `subscription_expired` until `trial_ends_at` was moved on in the copy). Add: Sizes → Half 100 / Full 180 saved, base price 100. Edit: Full → 190, Half removed (asked "Remove size Half?"), Quarter 60 added. One price on a sized item shows "Saving removes the sizes Full, Quarter." Empty size price → "Enter a price for Half, e.g. 120 or 120.50." with focus on that box, no request sent. [WORKAROUND] In the hidden browser pane screenshots can lag one step: read input values with `javascript_tool` before trusting a screenshot (a re-type doubled a size name to "QuarterQuarter").
- [CODE_FACT] Tests: `catalog/tests/test_item_sizes.py` 10; `apps.catalog apps.audit apps.inventory` 233 OK. Web: `tests/unit/itemSizes.test.ts` + 2 in `menuItemBody.test.ts`; vitest 1232, tsc, eslint clean.

## 2026-11-01 — Menu list: category rows instead of newspaper columns
- [CODE_FACT] User (bigdaycafe ticket, 2 burgers + 2 wraps): "why the alignment of menu items is not correct". `.quick-list` used CSS `columns: 17rem 3`, which pours headings and rows into one stream and cuts it into equal-height columns anywhere, so Zinger Burger sat alone at the top of column 2, above Classic Chicken Burger and with no BURGER heading. The same happens at every column edge on a long menu.
- [DECISION] Option 1 of 3 (picked over "never cut a category" — a 30-item category would make one very long column — and "repeat the heading", which needs measuring in JS): each `.quick-list__group` is a grid `repeat(auto-fill, minmax(max(17rem, (100% - 2rem) / 3), 1fr))`, gap 0.4rem 1rem, heading `grid-column: 1 / -1`. Same formula in every group, so rows line up across categories; ≥ 17rem and at most 3 columns as before; `.menu-row` margin / `break-inside` dropped. Counter and the table / token ticket share the CSS. quick-bill.md § Layout updated.
- [CODE_FACT] Checked on :3001 (worktree `../meelmate-menu-rows`, API :8000, democafe with photos hidden by a fetch patch in the page so the list look shows): Counter and T1 ticket at 1366 px = 3 columns at the same x in every category, 1920 px = 3, 1024 px = 1 (menu panel 545 px, same as before), 375 px = 1, no sideways scroll.

## 2026-11-01 — Item form sizes: name is a dropdown, + New size… for the rest
- [DECISION] User: "menu one price or size price the dropdown should use variants right not input field?" The Sizes rows (973b7a3) used `<input list>` + `<datalist>`: it looks like a plain box, the browser filters the suggestions by what is already typed (starter rows say Half / Full, so the list showed only "Half"), any spelling was accepted and saved into the size list, and the Variants tab next to it uses a real `<select>`. Option 1 of 3 picked (others: dropdown only with new names via the Variants tab; option 1 + the size-name list on the server per shop).
- [CODE_FACT] New rows are a `<select>`: "Pick a size", then `sizeNameChoices(variantNameOptions, rows, key)` (the Variants tab list minus names other rows have, case-insensitive; the row's own name always stays), then `NEW_SIZE_CHOICE` "+ New size…" which sets `SizeRow.typed` and shows a text box (same `isize-name-<key>` id, so the save check still focuses it) with a "Pick from list" link in the label row. Saved sizes keep the read-only box. On save `withListSpelling` gives a typed name the list's spelling ("quarter" → "Quarter") before the checks and the request. Web only, API unchanged.
- [CODE_FACT] The size-name list is still `localStorage` (`meelmate.admin.variant_names`, per browser) + defaults + names any item uses: a name added in the Variants tab on one computer shows on another only once an item uses it. Moving it to the server is option 3, not done.
- [CODE_FACT] Browser check on a DB copy (worktree API :8051 on `meelmate_sizedd`, web :3051, democafe e2e_mgr, trial moved on in the copy; copy dropped after): Sizes opens with Half / Full dropdowns, each hiding the other's name; Add size → "+ New size…" → box focused, typed "quarter" → saved Half 100 / Full 180 / Quarter 60, base price 60; Edit shows the three as fixed boxes and a new row's dropdown starts at Regular; Pick from list brings the dropdown back, focused. Tests: `itemSizes.test.ts` +4; vitest 1236, tsc, eslint clean.

## 2026-11-02 — Supplier printer: a copy of every KOT (slice 1)

- [DECISION] User: "each item may only send to specific printer as kot … there is also like one supplier counter where there will be printer that get every kot so that they can properly get all item organise on the tray". Per-category routing (KOT sections) already existed; the gap was one line → one station (`_KotRouter.station_for`), and every printer-map tick was exclusive. Choices (asked in two rounds): plain list slip (works on today's print app), add-on = new items only or full order (one choice per shop), cancel = small slip or full order with the item crossed (shop choice), categories + single items, 0 / 1 / many supplier printers per branch, each all tables or picked tables + Takeaway. Built in 4 slices; this is slice 1.
- [CODE_FACT] `PrintStation.is_supplier` (printjobs.0010). Several supplier printers can't share one station: a poll claims a job for one printer only, so each supplier printer gets its own station (`_supplier_stations` in `printer_map.save_printer_map`, kept while the printer keeps the tick in that branch, else deleted by `_drop_unused_suppliers` with its pending jobs set `cancelled`). `derive()` treats the `supplier` role as non-exclusive; `_is_section`, `get_section`, `_section_code` and the clash / still-used checks exclude supplier stations.
- [CODE_FACT] `enqueue_kot_jobs` no longer returns early when no station group prints: a shop with the kitchen on the KDS and only a supplier printer still gets the supplier slip with every line. Supplier `kot_type` auto = `addon` when the order has other fired lines or a non-cancel supplier job. Line dicts moved to `_move_line` / `_kot_line`.
- [CODE_FACT] Browser check on a DB copy (worktree API :8027 on `meelmate_supplier`, web :3007, superadmin token minted in the copy): printlab → Printers shows a Supplier chip on all 3 cards; ticking it on the Counter printer + Save → `Supplier` station on lab-mac. Test order T5: Kitchen [Ada pradhaman ×2], Bar [Lime soda], Supplier [both]; add-on Lime soda → Bar ADD-ON + `SUPPLIER - NEW ITEMS` ADD-ON with only the soda (print app `preview_job` text).

## 2026-11-02 — Supplier printer: pick tables (slice 2)

- [DECISION] User: "its also need to customize branch … one supplier or more" → each supplier printer takes **all tables** (default) or **picked tables + Takeaway & counter** (orders with no table: takeaway, token, Counter quick bill).
- [CODE_FACT] Picks live on the printer's own supplier station (`supplier_all_tables`, M2M `supplier_tables`, `supplier_takeaway`; printjobs.0011), so they go when the Supplier tick goes. An order's side = `order_table_ids` (primary + tables joined by a merge); a table move passes the old side (`from_table_ids`) so the supplier who set the old tray hears about the move too.
- [CODE_FACT] PUT keys missing = unchanged, `supplier_tables: null` = all; empty picks + takeaway off → 400 before writing (the save's last check rolls back too). The web card sends the picks only while Supplier is ticked, drops picks of other branches, and resets to all tables when the printer moves branch.
- [WORKAROUND] Hidden browser pane: `form_input` on a React checkbox changes the DOM only (React listens to click) and `computer` clicks fail; use `input.click()` from `javascript_tool`, and the native value setter + `change` event for a `<select>`.
- [CODE_FACT] Browser check (DB copy, printlab): Counter printer → Supplier tables → Pick tables → Hall 3, Hall 4 (+ Takeaway & counter on by default); warning listed Sit-out 1, Sit-out 2, Family 5, Family 6, AC 7, AC 8; Save → audit `supplier:T3,T4,takeaway`; orders: Hall 3 → Kitchen + Supplier, Family 5 → Kitchen only, Takeaway → Kitchen + Supplier.

## 2026-11-02 — Supplier printer: full order again (slice 3)

- [DECISION] User: add-on slip "dynamic like shop either need full slip or new slip but both it should be proper communicated", one choice per shop; cancel: "its dynamic feature i can choose both from the admin". Both choices sit in Superadmin → Printers → Supplier slips, defaults new items only / small cancel slip.
- [CODE_FACT] Stored on `BranchPrintSettings` (printjobs.0012), the same value on every branch, so no `core` migration (other worktrees add `core` migrations; two parallel `core.00NN` would clash on staging). The map reads the default branch's row.
- [CODE_FACT] Full-order slips use `kot_type: "new"` so no ADD-ON / CANCEL banner contradicts the `SUPPLIER - FULL ORDER` header; crossed rows reuse the agent's per-row `cancelled` (X + negative qty + `** CANCELLED **`, agents ≥ 0.3.0). A part removal (quick-remove copy with the removed qty) shows the line's new qty and the crossed part right after it. A cancel that leaves nothing (whole order) prints the small cancel slip.
- [WORKAROUND] The agent counted crossed rows in Total Qty; `render.build_kot` now skips them on non-cancel KOTs (next print app build; 1.2.5 still prints the higher total on full-order cancel slips).

## 2026-11-07 — Running numbers past 9999 (slice 1, money safety)
- [CODE_FACT] Order / PO / receive / transfer numbers used `Max("number")` on text; "ORD-9999" > "ORD-10000" as text, so order 10,001 tried ORD-10000 again → unique-key 500 for that shop.
- [DECISION] New `core.RunningNumber` (tenant, key, last_value) + `core/running_numbers.py`, seeded numerically from existing rows, skips taken numbers; reset for go-live deletes the rows. Contract: docs/v2/types/running-numbers.md.
- [DECISION] Slice 1 server fixes, same day: qty > 0 and ≤ 999 on order / bill lines (TKT 5, BIL 3; fractions still allowed, not sure no client sends them); table_label ≤ 64 and table name ≤ 128 (were 500s); renaming to a removed table's code → 400; hold message in shop time; one open ticket per table with a table row lock (Q6); sale deduction may go below 0 so a paid bill always closes (Q4); a printed job stays printed on late acks (CAT 8 part 1). Claiming-app-only ack left for later (unsure which clients ack).

## 2026-11-15 — Reports: print a sales statement (Mazak)

- [DECISION] Client ask (Mazak): "print a sales statement daily, weekly, monthly, and for a from–to range". Reports → **Print** (next to Download CSV) opens a **Sales statement** preview on the page with **Print now** / **Close**; Print now = browser `window.print()`, no new print-agent job kind (old print apps would not know it). One 72 mm column, `@page` margin 3 mm, so the same sheet prints on 80 mm thermal paper and on A4. Contract: reporting.md § Print sales statement.
- [CODE_FACT] DayReport had no shop name, no discount total and only the top 10 items, so three additive keys: `shop_name`, `discount_total` (Σ `discount_amount` + `line_discount_amount` of closed bills, in the existing aggregate) and `item_sales` (every row of the existing grouped top-items query, most money first, ≤ 500; `top_items_by_revenue` is now its first 10). No extra query. An older API prints the top 10 with "Top 10 items only".
- [CODE_FACT] Item amounts are `InvoiceLine.line_total` (qty × price + the line's GST, before discounts), as `top_items` always was, so with GST or discounts the item list does not add up to "Item sales" (`subtotal`): the sheet says "Item amounts include GST" / "… are before discounts" under the list.
- [CODE_FACT] Code: `web/src/lib/admin/salesStatement.ts` (pure, vitest `tests/unit/salesStatement.test.ts`), `components/admin/SalesStatement.tsx`, `styles/sales-statement.css` (print rules scoped with `body:has(.ss-print-root)`, as day-close's 80 mm print). New `print` icon in AdminIcon.
- [CODE_FACT] Browser check on a DB copy (worktree API :8020 on `meelmate_print` migrated, web :3005 `next dev`, democafe e2e_mgr, trial moved on in the copy; copy dropped after): custom 20–30 Oct → 28 bills, Discounts - ₹12.50, GST, Cash / UPI / Card, 7 item rows with sizes; Today → single date and ₹0.00 lines. Print layout checked by applying the `@media print` rules on screen at 320 px (real print dialog / thermal paper not tried).

## 2026-11-15 — Sales statement: 80 mm or A4 paper

- [DECISION] Mazak may add an A4 printer, where the 72 mm column looked like a thin strip. The preview now has **80 mm bill printer** / **A4 paper**; the pick is remembered per PC (`localStorage` `mm.admin.salesStatementPaper`, try/catch, default 80 mm). 80 mm is unchanged. A4: full page (`@page` A4, 14 mm), big heading, Sales and Money received side by side, Items sold table Item · Qty · Amount with tabular numbers, repeating header, rows kept whole, "Printed from MeelMate", page numbers via `@page @bottom-right` (Chrome / Edge 131+ only). Contract: reporting.md § Paper choice.
- [CODE_FACT] `item_sales` is grouped by `InvoiceLine.name_snapshot`, which already holds the size ("Alfaham (Quarter)"), so there is no separate size to split: no Size column, the name prints as is.
- [CODE_FACT] The `@page` rule is now rendered by `SalesStatementSheet` in a `<style>` (`statementPageCss(paper)`), since one global `@page` cannot differ per layout. A4 print takes the app out of the flow (`display: none` on everything that is not the sheet or its ancestor, ancestors reset to plain blocks) instead of the 80 mm `visibility: hidden` + absolute sheet, so a long list paginates normally with no blank pages from the hidden app.
- [CODE_FACT] Browser check on a DB copy (`meelmate_ssa4`, API :8020, web :3005, democafe manager, Last month = 54 bills, 11 item rows; copy dropped after): print rules applied on screen at 794 px (A4) and as-is for 80 mm; phone 375 px stacks the two blocks, no sideways scroll, paper buttons 44 px; reload + Print reopens on A4. Real print dialog / A4 printer not tried.

## 2026-11-15 — Expenses book: backend (Mazak)

- [DECISION] Mazak's handwritten list asked for expense vouchers, salary vouchers and a purchase list; the owner approved the "Expenses book" design on 2026-11-15. Built as its own plan module `expenses.book` (area Business, needs POS billing), in the Everything preset only. No data migration: a shop has a switch only when its plan has an enabled row, so every existing shop keeps it off until superadmin turns it on. Contract: docs/v2/types/expenses.md (written first; the web screens are built from it).
- [DECISION] Salary is **owner only** (approved preview: "Only the owner writes salary", same as the salary plan of 2026-11-01), although the build brief said owner/manager. Caps: `expenses.write` = owner, manager, cashier, waiter while `waiters_can_bill`; `expenses.manage` = owner, manager; `expenses.salary` = owner. Changing it for managers is one line in `ROLE_MATRIX`. Everyone without the salary cap never sees a salary entry, incl. Admin › Audit log (`audit_logs` excludes `staff.salary_set` and salary `expense.*` rows).
- [DECISION] Cashier window: without `expenses.manage` the list is the request branch, today + yesterday; a cashier cancels only their own entries and only while the entry's till is still open. Owner / manager cancel anything they can see; a cancel after the day closed never changes the immutable Z report.
- [DECISION] Day close: cash expenses are their **own line** (`cash.expenses_cash`), not CashMovements. `Expense.cash_session` is set at save time (cash, Day close on, till open on the branch; `cashdesk.services.lock_open_session` locks the till row, so a save and a close never cross); the expected-cash formula subtracts active linked entries, so a cancel puts the cash back at once and pay-outs / refunds / variance keep their meaning. A saved entry with no till open is not in any till (`till: null`).
- [DECISION] Z slip on paper: print apps 1.2.5 / 1.2.7 have no expenses line, so the **print job payload** (`printjobs.services.z_paper_payload`, not the snapshot) folds cash expenses into `cash.pay_outs` + one `cash_movements` pay-out row per expense ("Expense V-0007 Chicken"). The paper adds up on every version; no print-app change needed for Z.
- [DECISION] Voucher slip path: the print app has no generic "pre-laid-out text" kind (every builder has a fixed layout; old apps only claim the kinds they list in `kinds=`; faking a bill would print BILL + totals). So: new kind `expense_voucher` (printjobs.0016, choices only), never in `LEGACY_AGENT_KINDS`, and **not even queued** unless a print app that takes the branch's bills reports ≥ 1.2.8 (`EXPENSE_VOUCHER_AGENT_VERSION`, `bill_printer_agents` follows `agent_routing_q`). Otherwise the create answer says `voucher_print.status = "browser"` and carries the `voucher` payload for browser printing — Mazak on 1.2.5 / 1.2.7 prints vouchers from the browser. Shop switch `ExpenseSettings.voucher_print` (default off), superadmin only (`/ops/tenants/<id>/expenses/`).
- [DECISION] Settings live in the expenses app (`ExpenseSettings`), not on `Tenant`, so no `core` migration (parallel worktrees adding `core.00NN` clash on staging).
- [CODE_FACT] Report "Sales" uses the new `reporting.services.net_sales_for_range` (closed bills − credit notes, the same pieces as the day report's `net_sales_total`); a test asserts both screens show the same figure. Day report gets an `expenses` block only while the switch is on (salary only for the owner, via `build_day_report(include_salary_expenses=…)`).
- [CODE_FACT] Migration 0031's test compared plan rows with `ALL_MODULE_KEYS`; it now uses the migration's own frozen `ALL_KEYS` (a module added later gets no row). Module count tests 20 → 21, `REPRESENTATIVE` gate row added, shop reset lists `expenses.Expense` as wiped (group "Expenses") and types / settings / salaries as kept; switch-off popup counts "expense entries".
- [CODE_FACT] Idempotent create: `client_uuid` (unique per shop when set) returns the first entry with 200 + `meta.replayed`; `@idempotent` also covers `Idempotency-Key`. The voucher job's `client_uuid` is uuid5 of the entry, so one save prints once.
- [WORKAROUND] `from` alone on the expenses list / report means "from that day up to today" (the reporting helper treats it as one day); documented in expenses.md.


## 2026-11-15 — Expenses book: web screens (Mazak)

- [DECISION] Built to the approved preview: Admin › Expenses (`/admin/expenses`, Reports group) with tabs Book / Report / Salary sheet, and POS › Expenses (`/pos/expenses`) with the same Book. Tabs, the Salary chip, `+ Add type` and the month cards follow `permissions` from `GET /expenses/settings/`, never the role name; a cashier sees no Salary chip and no salary data, and the salary sheet is never asked for. Contract: expenses.md § Web.
- [DECISION] POS gets its own page, not a sheet over Counter: reached from the name menu ("Expenses", only for roles that may bill, so a waiter without `waiters_can_bill` never gets a 403) and from POS › Day ("Expenses…" next to Pay-in / pay-out). It works with Day close off too. `featuresForPosPath('/pos/expenses')` = POS billing + Expenses.
- [DECISION] POS saves go through the offline outbox (`mutateOrQueue`, kind `expense.create`, a money job, label "Expense"); `Idempotency-Key` = the body's `client_uuid`, so a replay never makes a second voucher. Offline, the form says the entry is kept on this device; its voucher is printed from the list after it syncs. Admin saves are online only.
- [DECISION] Staff for a salary voucher is picked from `GET /expenses/salary-sheet/` (active staff, shows their balance), not a free-text name as in the preview, because the API needs `staff_id`. Month picker "For month" 12 back … 1 ahead.
- [CODE_FACT] Voucher print = the sales-statement approach: `VoucherSlip` with `printable` gets `.exp-print-root` + an inline 80 mm `@page`, and `@media print` in styles/expenses.css hides everything else. `window.print()` runs only when the answer's `voucher_print.status` is `browser` (save or a row's Print); `queued` shows "Voucher sent to the bill printer." The slip on screen follows the form while typing (draft, number `V-····`), then shows the saved voucher.
- [CODE_FACT] `DayReportView` (POS Day X / Z, Admin Day close) shows "- Expenses (cash)" under Pay-outs and an Expenses block from `expense_rows` only when the keys exist; older Z snapshots look as before. Admin Reports shows an Expenses card when the day report has `expenses`.
- [CODE_FACT] Module catalog fixture now 21 switches (`expenses.book`, business, needs POS billing); planModules / planModulesPanel count tests 20 → 21.
- [CODE_FACT] Browser check on a DB copy (`meelmate_exp`, worktree API :8020 migrated, web `next start` :3005 built with `NEXT_PUBLIC_API_BASE=:8020`; democafe Expenses + Day close on and trial moved on in the copy only; copy dropped after): owner booked Chicken UPI, a Salary advance for Kitchen and Vegetables; monthly salary set for two staff; superadmin switch On → saves printed in the browser ("no bill printer is set up"); cashier e2e_cash saw no Salary, booked Gas twice and cancelled one ("Entered twice", struck through), Oil UPI; X report showed Expenses (cash) ₹6,740 and every row; phone 375 px no sideways scroll. `window.print` was stubbed in the pane (real print dialog / thermal paper not tried); `preview_start` reads only the main folder's launch.json, so the :3005 web ran from Bash.

## 2026-11-15 — Print app 1.2.8: expense vouchers on the bill printer
- [CODE_FACT] MeelMate Print 1.2.8 = 1.2.7 + `render.build_expense_voucher` in `BUILDERS`, `"expense_voucher"` in `Config.job_kinds()` (poll `kinds=` now ends `,expense_voucher`), fallback by `payload.doc`, tray label "Expense / Salary voucher V-…", preview `--kind expense_voucher`. No other change; the server gate (`EXPENSE_VOUCHER_AGENT_VERSION`) needs no edit. 3 fixtures (expense, salary copy, cancelled) in the 58/80 mm fit + ESC/POS frame tests; print-agent tests 379 OK.
- [DECISION] The voucher's note prints only from the server's `rows` (it is already a row), so it is never printed twice; amount uses `_grand_total(label="AMOUNT")` like BILL AMOUNT.

## 2026-11-15 — Malayalam off the Expenses screens
- [DECISION] Asked: Malayalam not needed in the expense box now; plan a separate "Malayalam version" module (shop On / Off) later. Web no longer draws `name_ml` / `type_ml` (type chips, today's list, Add type box — Malayalam input removed, report bars, browser voucher slip, Admin / POS page titles). API, models and seeded Malayalam names unchanged so the future module only has to show them again.

## 2026-11-15 — Business day ends at 5 am everywhere
- [CODE_FACT] Before: Day close used 05:00 (`CASHDESK_DAY_CUTOFF_HOUR`) but Reports (`reporting.services._day_bounds` time.min..time.max), Bills list, Top sellers, Expenses, printer roll use and Waste (server tz!) split at midnight. Mazak 1–14 Nov: 9 bills 00:00–01:06 (₹3,720) on the next day in Reports.
- [DECISION] User: "day ends at 5 am". `Tenant.day_end_hour` (0..8, default/db_default 5, core.0042) + `apps/core/business_day.py`; all sales/expense views use it; printed bill, numbering/FY, GST registers, audit, attendance, reservations stay calendar. Owner sets it in Shop profile › Business day, superadmin in POS screen. Sales by hour rows in business-day order; web `activeHours` is row-order based. Old nights regroup on the fly (no data change); Z snapshots untouched.
- [CODE_FACT] Web: `tenantLocale` caches `day_end_hour`; `businessTodayYmd/businessTodayDate`; `DateRangePicker getToday` on Reports, All orders, Expenses report only.

## 2026-11-15 — Parcel customer name + phone (takeaway-tokens.md § Parcel contact)
- [DECISION] Asked by a shop: parcel customers wait outside, a token alone can't reach them. Choices: optional, prints under TOKEN on the bill AND the kitchen slip, all shops (no switch), Unpaid bills / Open orders show it with a tap-to-call link and a search box (name, phone digits, token).
- [DECISION] Stored on `Order` (`parcel_name` 64, `parcel_phone` 20; orders.0018, db_default ""), not on `Invoice.buyer_*`: the GST buyer box exists only once a bill is made, only on the ticket, and prints small under "Bill to". Set on `POST /orders/` + quick-sale (new order only; a `client_uuid` replay changes nothing) or `POST /orders/<id>/contact/` (open order or open pay-later bill; else 409 `order_closed`).
- [CODE_FACT] `apps/orders/contact.py` holds the rules (5..15 digits, optional leading +, single spaces / dashes between groups; name spaces squeezed) + `ParcelContactFields` serializer mixin (order create + quick sale + contact bodies) + `contact_payload`. `printjobs.services.token_payload` now also returns the two keys, so every KOT / ADD-ON / CANCEL / move slip carries them; `billing/receipt.py` adds them to bill payloads; `UnpaidBill` and both open-order lists carry them. Web `lib/pos/parcelContact.ts` mirrors the phone rule.
- [DECISION] Phone = personal data: audit `order.contact.update` holds only `has_name` / `has_phone`; not in reports, exports or history search.
- [CODE_FACT] Print app 1.2.9: `_token_block` prints a bold centred `Rahul - 98470 12345` under `TOKEN N` (or alone with no token); a name that is all non-ASCII is left out ("?"). Older apps ignore the keys, so shops need 1.2.9 for the paper line; screens work at once.
- [WORKAROUND] Ticket header (Token + Parcel + Move) has no room for another button even at 1366 px (it pushed the token badge over the title): the ticket's Customer action is a thin "+ Customer name / phone" / "Edit" link under the title instead. Unpaid bills' drop-down inherits the dark top bar's light text colour, so its contact line sets `color: var(--ink)`.

## 2026-11-15 — Payroll steps 1–3 + staff with no login
- [DECISION] Payroll = plan module `hr.payroll` (Team, needs core.staff, Everything preset only), cap `payroll.manage` owner only; staff with no login lives in core Staff for every shop (User.full_name / phone / job_title / can_sign_in, core.0043, db_defaults). Salary payments stay Expenses salary entries (one money record; Day close / vouchers / reports count once); Payroll Pay works with the Expenses module off.
- [CODE_FACT] apps/payroll: PayRate (history by effective_from), PayAdjustment, PayrollMonth (lock snapshot). Monthly = amount / days_in_month per day with a rate; daily / hourly from `shift_report.build_report` (present/still_in 1, half_day 0.5; worked_seconds); legacy StaffSalary only when no PayRate; current rate mirrored into StaffSalary. Server 1808 tests, web 1357.
- [WORKAROUND] Pay setup: the DatePicker trigger's min-width 13.5rem (date-range.css) spilled over Save so a tap opened the calendar — `.pay-setup-form .dr-trigger { min-width: 0 }` (same as Orders toolbar). Sheet row buttons kept on one line (`white-space: nowrap`).
## 2026-11-15 — Owner tabs in the phone app + day report `by_day`
- [DECISION] (user picks: same app, bottom tabs, Today + Bills + Menu, shop switcher) Owner / manager sign-ins open on an Owner screen in `meelmate-app` with Today · Bills · Menu · More; other roles keep the Floor. More → Take orders opens the Floor. Contract `docs/v2/types/owner-app.md`. Tabs follow `/tenant/me/` features: Bills needs `billing.bills` (off at Mazak, it showed "switched off"), Menu `catalog.menu`, Yesterday hidden without `reports.sales`.
- [CODE_FACT] A login is tied to one shop (`User.tenant`, username `slug__login`), so there is no cross-shop owner account. The switcher keeps one saved sign-in per shop in the Keychain (`meelmate.pos.saved_shops`); switching = making that session current, no password.
- [WORKAROUND] The app's `api()` clears the stored session on any 401, even for a call made with another shop's token, so the switcher makes the saved shop current first and only then checks its token; an expired one drops that entry and opens Login for that shop.
- [DECISION] (user) Menu: turning a dish off asks "Turn off X?" (Keep on / Turn off); on stays one tap; the "X: available." note hides after 3 s. A horizontal ScrollView of chips in a column stretched every chip into the free space (Bills, empty list): chip rows are `flexGrow: 0`.
- [DECISION] (user picks: daily bars, server change over 7 phone calls) `GET /reporting/day/` gains `by_day` `[{date, bills, sales}]`, one row per business day (date of `closed_at − day_end_hour` in the shop tz, business-day.md), empty days 0 / "0.00", one GROUP BY; it rides in the dashboard window, so shops with Reports off get the bars too. The phone's Today tab draws 7 bars (today orange, tap for sales / bills / avg, change vs the week before, best / slowest day); no `by_day` → card hidden.
- [CODE_FACT] First built on a 30 Oct base (main folder's local v2/foundation was 38 commits behind), with calendar days; rebuilt in worktree `../meelmate-report-by-day` on ffe6b10 after the 5 am business day landed. `apps.reporting` 87 tests OK (3 new: 00:30 / 04:59 / 05:00 edges, day_end_hour 0, branch scope), no migration. App 1.8.1 (owner tabs, no bars yet) on the demo phone, production.

## 2026-11-15 — Pre-bill copies (Print bill gives 2 identical slips)
- [CODE_FACT] Mazak had `print_copies.bill = 2` but "Print bill · pay later" printed 1: pre-bill payloads are `is_provisional` and `with_copies` never adds `copies` to them. And `copies` on a bill makes the print app add ORIGINAL FOR RECIPIENT / DUPLICATE FOR SUPPLIER lines (render.bill_copy_label), so copies could not give identical slips anyway.
- [DECISION] New `print_copies.pre_bill` (1–3, superadmin, same endpoint / audit): `enqueue_pre_bill_if_enabled` queues that many separate identical PRE-BILL jobs (first one returned). No migration (JSON field), no print-app change; web COPY_KINDS row "Print bill (pay later)", excluded from the 0.7.0 agent warning. Paid-bill printing unchanged.

## 2026-11-15 — Reports: Print on bill printer (print app 1.3.0)
- [CODE_FACT] Reports › Print (80 mm) used `window.print()`, so the computer's print window opened; at Mazak the KP307 is driven by the print app over USB and isn't a Windows printer.
- [DECISION] User picked the print-app path: web sends its built sheet to `POST /reporting/statement/print/` (cleaned, nothing computed), server queues kind `sales_statement` on the Bills station only for print app ≥ 1.3.0 (`bill_slip_route`), else `browser` + reason; print app 1.3.0 `build_sales_statement`. printjobs.0017 (kind choice). Tests: server statement 6 + gates, print app 384, web 1360.
## 2026-11-02 — KOT sections pick single items (slice 4)

- [DECISION] User: "Categories + single items" — e.g. Beverages → juice counter but one dish to another counter. `MenuItem.print_station` and the router's item → category → kitchen order already existed; only a way to set it was missing (catalog API read-only since 2026-10-18).
- [CODE_FACT] `set_print_station_items` mirrors `set_print_station_categories` (moves an item between sections, unlisted active items back to ""); `delete_kot_section` now clears items too (`items=True`). The map ships `items` (active, menu order) for the drawer's search; ~200 items on the 15 s poll is a few KB.
- [CODE_FACT] Not supported: sending one item back to the plain KOT printer while its category sits in a section (the map save clears codes of Kitchen / Bills stations from items). Pick the category's other items one by one instead.
- [CODE_FACT] Browser check (printlab DB copy): Bar → Edit → Single items → search "dosa" → Dosa (In Breakfast.) ticked → Save section → row "Bar · Beverages + Dosa"; order Dosa + Idli sambar → Bar [Dosa], Kitchen [Idli sambar], Supplier [both].


## 2026-12-03 — Call audit + Round 1 deploy A (server only)
- [CODE_FACT] Live API log, 24 h to 3 Dec: 58,129 requests, ~121 real sales actions (quick-sale 57, settle 26, payments 19, close 19). `GET /print-jobs/` 37,859 (print app poll every 1 s, `print-agent config.py DEFAULT_POLL_SECONDS`), heartbeat 4,098 (10 s), unpaid 4,080 + `/orders/` 3,977 (Counter 8 s), printer pill agents 2,481 (15 s). Report `docs/v2/design/call-audit.html`.
- [CODE_FACT] Before (test_call_costs): menu list 51 queries for the seed menu, 101 after +24 dishes (+2 per dish: `obj.tenant` load + lazy `tax_profile` / default profile per item); staff "printed?" check ran the stale-job UPDATE every call; printer list 10.
- [DECISION] User: keep the stack, optimise; Round 1 = server only in two deploys (A low risk, B heartbeat + poll auth). Sweep window 2 s (plan said 3 s; 2 s keeps "not printed" closer to the 5 s timeout).
- [CODE_FACT] After: menu 10 queries for any size; "printed?" check 5 queries, no write inside the 2 s window; printer list 9 with setup ticks from the cache. `CONN_MAX_AGE` is applied after `local_settings` (which replaces DATABASES), setdefault 60 + `CONN_HEALTH_CHECKS`, env `DJANGO_CONN_MAX_AGE` (0 = off) passed in `docker-compose.prod.yml`.
- [WORKAROUND] Money paths (`claim_agent_jobs`, `pre_bill_on_its_way`, `print_bill_on_request`) keep the unthrottled `expire_stale_print_jobs`; only heartbeat + staff list use `expire_stale_print_jobs_now_and_then`.

## 2026-12-03 — Promoted items report test failed early in the morning

- [CODE_FACT] `test_promoted_items` built its times from the real clock. A promotion ends by itself at the shop's day end (05:00), so at 06:50 a run started "2 h ago" (04:50) lasted 10 minutes and the 05:50 sale counted 0 (`test_stopped_run_counts_only_until_it_stopped`, failed ~05:00–08:00 IST; other tests in the file had the same risk). The report was right; the test was not.
- [WORKAROUND] `PromotedReportTests.setUp` moves `django.utils.timezone.now` to yesterday 14:00 shop time and lets it keep ticking (a frozen clock makes a sale "now" equal the report's "now", and an open run counts only `created_at < now`, so every count was 0). Proof: the same file with the clock at 06:50 fails exactly as before; at 14:00 all 6 pass.

## 2026-11-15 — Expenses tab in the phone app's Owner tabs
- [DECISION] (user, for Mazak) Expenses tab shows only while `expenses.book` is on, placed before More. All four parts: book + list + totals, manage types, salary vouchers (owner only), Sales − Expenses = Left. No server change (expenses.md endpoints).
- [DECISION] (user picks "Correct button") The server never edits an entry (a voucher book: cancel with reason, then book again), so the phone's **Correct** asks a reason, cancels the voucher and opens a new one filled with the old values. "Edit" exists only for types (add / rename / hide).
- [CODE_FACT] Dates come from `GET /expenses/settings/` `today` (the shop's business day for expenses), not the phone clock. meelmate-app `feature/owner-tabs`, jest 174 passed.

## 2026-12-03 — Phone: Reports tab, Quick bill, printer pill; day report `by_item`
- [DECISION] (user) Owner app gets a Reports tab with a standard date dropdown (max 3 months, no all-time), Most selling by Plates / Money with a category filter, Busy hours with a Money / Bills switch, Slow dishes, Sales vs expenses; Billing opens Tables when the shop has them, else Quick bill (no list); Quick bill's switch is "Eat here / Takeaway" (Parcel renamed: same meaning, packed); the extra "Takeaway order" choice is gone (pay later = Print bill).
- [DECISION] (user picks "Mark old menu") Mazak re-entered its menu in Dec 2026 (each size its own dish, lower-case names), so old and new names both sold ("Madhooth Chicken Quarter" ₹190 vs "madhooth chicken qrtr" ₹200). Reports tag sold dishes no longer on the menu as "Old menu" instead of merging them.
- [CODE_FACT] `GET /reporting/day/` gains `by_item` (reporting.md): one row per menu item, sizes merged, with category; active items (0 sold too) plus inactive items that sold; built inside `_slow_items` from the same two queries (no extra query). Note: Mazak's new menu makes each size its own item, so `by_item` does not merge its sizes; the category chips group them.
- [WORKAROUND] The app is edge-to-edge (RN 0.87), so Android no longer resizes a Modal for the keyboard or keeps it off the 3-button nav bar; every owner pop-up now pads with `useSheetBottomPad` (the older ticket sheets already did).
- [CODE_FACT] First phone Quick bill sent one-size dishes with no size (Lime soda has Regular / Large; it opened no picker) and said "printed" at a shop with no print app; fixed before the VP RESTO test: cash Token 1 ₹100, pay-later Token 2 ₹53 settled by UPI, Today ₹153 / 2 bills. Test shop rule: prod shop `vp` only, never Mazak.

## 2026-12-12 — Call audit round 1, deploy B (print app poll + heartbeat)
- [CODE_FACT] Measured before: an idle print-app poll cost 3 queries (middleware shop + branch, then the shop again by token); a steady heartbeat cost 19 (8 of them the same printer-station list, read by the serializer, `prints` and `setup` separately) plus ~4 more when the stale-job sweep ran. `update_or_create` rewrote the whole agent row every beat.
- [CODE_FACT] After: idle poll 0 queries (`PrintAgentIdlePollMiddleware` before `TenantMiddleware`, Redis `mm:pj:agauth:<slug>` = tenant id + sha256 of the token, written by each full agent poll); every agent call skips the token lookup when the slug's shop holds the token (`hmac.compare_digest`); heartbeat 8 (≈13 with the sweep): one row read, `save(update_fields=changed + last_seen + updated_at)`, stations prefetched once and shared. Reply unchanged (test compares with the old builder).
- [DECISION] The quick poll answer can only be `[]`. Any `Tenant` save/delete drops the shop's `agauth` key (new token, suspend, plan / module change), so a refused token or a suspended shop is refused on its very next poll. No `Tenant.objects…update()` callers exist; keep it that way or call `forget_agent_auth`.
- [WORKAROUND] The quick answer is a plain `JsonResponse`, so tests read it with `res.json()`, not DRF's `res.data` (`test_poll_shortcut.poll` changed).
- [DECISION] (user, 2026-12-12) Production vs Sales module (`production-vs-sales.md`): the **old recipe (`inventory.RecipeComponent`) is removed for every shop** — sales no longer check (oversell gate) or take stock (`sale_deduct`), credit notes put nothing back; old rows kept, no screen / API. Prod check the same day: only demo shops bigdaycafe + vp had old recipes; Mazak none.
- [CODE_FACT] New app `apps.production` (switch `inventory.production`, owner + manager via `Cap.PRODUCTION_MANAGE`): `ProductionDish` (make_mode piece / pot, extra_cost_per_sale) and `ProductionRecipeLine` (menu_item, variant null = main, stock_item, qty_min ≤ qty_normal ≤ qty_max). `StockItem.usable_pct` (db_default 100). Cost rules in `apps/production/costing.py` (usable cost = cost ÷ usable %; own size lines else main × recipe_share; extra × share), shared by the recipe screen and Reports › Profit per item (now 3 queries). Demo seed writes Production lines; demo history books kitchen use as `adjust`.

## 2027-01-01 — Kitchen never misses a dish (Big Day Cafe, 5 fixes)
- [DECISION] (user: "Fix all 5") − / + on a sent dish prints a CANCEL / ADD-ON slip with only the difference; a dish whose KOT section has no printer prints on the main kitchen; a failed kitchen slip shows a red band with a beep on every POS screen; printed kitchen slips can be reprinted (ticket → More → Kitchen slips); the offline table bill uses the shop's tax settings (was a flat 5% on top).
- [CODE_FACT] `set_line_quantity` → `_print_quantity_change` passes a copy of the line whose quantity is the difference; `kept_quantity` lets a full-order supplier slip list the plates sent before. The phone app calls the same endpoint, so its − / + print too, with no app update.
- [CODE_FACT] The alert costs no extra call: failed slips ride in `meta.failed_slips` of the pill's `GET /print-jobs/agents/`, which now also runs the timeout sweep.
- [WORKAROUND] REPRINT is written into `station_name` and `reason`, fields print app 1.3.0 already prints, so shops need no new print app.
- [CODE_FACT] `payroll RateTests.test_mirror_into_staff_salary_and_delete` fails on the 1st of any month (this_month == today), also on live code 51c68f2.
- [DECISION] (user: "multiple item cancel then it send to KOT instead of each item") − / bin on sent dishes mark plates; Send cancel sends them all with one reason, one PIN and one CANCEL slip per kitchen (`POST /orders/<id>/cancel-items/`, void-line.md). `of` (the quantity on screen) makes a repeat a 409, so no idempotency key is needed. Open question: remove + on sent dishes (extra plates only from the menu).
- [DECISION] (user: "Kitchens only") Supplier slips → "When an item is cancelled" gets **No slip** (`supplier_cancel: "none"`, migration printjobs 0018, no database change); default stays the small slip, so other shops do not change. Set it for Big Day Cafe on go-live.
