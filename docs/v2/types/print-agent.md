# Print agent — MeelMate ERP V2

Cafe-side process that polls `PrintJob` queue and drives a local ESC/POS printer.
Web POS / Admin **never** open USB or Bluetooth.

Feature key: `hardware.print` (jobs enqueue regardless; agent is the consumer).

## Architecture

```
POS / API
  close bill / send kitchen
       ↓
  PrintJob status=pending  (payload JSON)
       ↓
  print-agent (this package)
       ↓
  transport: auto | usb | bluetooth | dry-run
       ↓
  ESC/POS bytes → Food Chow / any ESC/POS 58mm
       ↓
  POST /print-jobs/<id>/ack/  printed|failed
```

**Swap printer later = new profile + config**, not a POS rewrite.

| Layer | Stays stable | Changes per hardware |
|---|---|---|
| `PrintJob` payload (bill / kot / kot_move / credit_note / z_report / drawer_kick JSON) | yes | no |
| ESC/POS layout (`render.py`) | 58 mm (32 cols) + 80 mm (48 cols, Font A) | Star/ZPL later |
| Profile (USB ids, BT port/baud, cut, cols) | Food Chow lab defaults | new yaml / named profile |
| Transport (`usb` / `bluetooth` / `auto` / `dry-run`) | interface | OS serial path |

Planned (not required yet): yaml `profile: foodchow_h58` → later `epson_tm_t20` / `generic_escpos_80mm`.

## Lab profile (Food Chow / HOIN HOP-H58)

```
usb_vendor_id:  0x0456
usb_product_id: 0x0808
paper: 58mm (print width ~48mm / 384 dots)
protocol: ESC/POS
bluetooth: SPP /dev/cu.BlueToothPrinter baud 9600, PIN 1234
```

## Stations, claim and drawer (agent 0.4.0)

- **Poll** `GET /print-jobs/?status=pending&agent_id=<id>&stations=<codes>&branch=<code>&kinds=bill,kot,kot_move,credit_note,z_report[,drawer_kick]`
  (`kot_move` from 0.5.0 — see "Table moves").
  The server **claims** what it returns (`pending → printing`), so two agents never print the same
  job. The agent still acks `printing` → `printed` / `failed` as before.
- **Stations** (`stations:` in config, or assigned in Admin → Printer, which wins): the agent only
  gets jobs for those stations. Empty = catch-all: every unrouted job plus stations no live
  station agent serves (single-printer cafés need no change). See print-jobs.md § Routing.
- **Heartbeat** also sends `stations` + `branch` so Admin shows what the agent declares.
- **Drawer kick** (`kind: drawer_kick`): only `ESC @` + `ESC p m t1 t2` (m 0 = pin 2, 1 = pin 5;
  t = ms / 2, clamped 1..255). No paper, no cut. Asked for only when `cash_drawer: true`
  (default) — set `false` on printers without a drawer cable.
- **Older agents** (< 0.4.0) keep working: they poll without `agent_id` (catch-all), never get
  `drawer_kick` jobs, and print station KOTs without the station header.

```yaml
stations: [bar]        # codes from Admin → Printer → Stations; [] = everything else
branch: ""             # optional branch code (multi-branch shops)
cash_drawer: true      # drawer cable on this printer
kot_layout:            # per station; "default" applies to all
  default: {show_station: true, big_items: false, show_seat: true, show_notes: true, copies: 1}
  kitchen: {big_items: true}
```

## Modifiers (agent 0.5.0, 2026-10-17)

- KOT `lines[].modifiers: string[]` → one `  + Name` row per modifier under the item, before the
  kitchen note (max 12, each cut at 40 chars, wrapped rows indented). Same size as the item line
  (`big_items`), not bold. CANCEL KOTs print them too.
- Bill / credit note `lines[].modifiers: [{name, price}]` → `  + Name` under the item name, with
  ` (20.00)` when price > 0. Display only: the line rate/amount already include them.
- Older agents ignore the key (the KOT shows the dish without its options), so a shop with active
  modifier groups must run ≥ 0.5.0 (`modifiers.md`; admin Printer page warns from heartbeats).
- Fixtures `kot_modifiers.json`, `bill_modifiers.json` (real democafe payloads, generated in a
  rolled-back transaction).

## Table moves (agent 0.5.0, 2026-10-17)

- New job kind `kot_move` (table-moves.md, payload in print-jobs.md § KOT_MOVE): food already
  being cooked changed table. The agent asks for it in `kinds=`; the server never sends it to an
  agent that does not (agents < 0.5.0 would print an unknown KOT type as a NEW KOT and the
  kitchen would cook it again).
- Prints: station header (like a KOT), `** TABLE MOVE **`, `T3 -> T5` (double size, bold),
  `Kot No <order>` + time, `Now on <ticket>` when the lines landed on another ticket, the lines
  (qty, `[seat]`, `  + modifier`), `Moved Qty`, footer `Deliver to T5 - do not cook again`.
  Uses the station's `kot_layout` (header, big items, seat, copies).
- Fixtures `kot_move.json` (shift, unrouted) and `kot_move_bar.json` (move lines, bar station),
  real democafe payloads generated in a rolled-back transaction.

## Item discounts / complimentary (agent 0.5.0, 2026-10-17)

- Bill `lines[].discount: {type, value, reason, amount} | null` (line-discounts.md) → one row under
  the item, after its `qty x rate` detail: `  Complimentary (Staff meal)   -220.00`,
  `  Discount 10% (Regular)   -22.00`, `  Discount (Birthday)   -20.00` (fixed). When the label does
  not fit (58 mm), the kind + amount stay on the row and `(reason)` wraps below it, indented.
- Totals: `Item discounts` (`line_discount_amount`) and `Complimentary` (`no_charge_amount`) rows
  right after Subtotal, before the bill discount. `is_no_charge` → `COMPLIMENTARY - NO CHARGE`
  banner (bold, double height) at the top with the other banners.
- Z / X report: when the snapshot has `item_discount` / `no_charge`, SALES prints
  `Discounted bills`, `Bill discounts`, `Item discounts`, `Complimentary (n items)`; older Z
  snapshots keep the `Discounts (n bills)` row.
- Older agents ignore the keys: the bill still totals correctly (taxable values are net), it just
  lacks the per-line explanation.
- Fixtures `bill_line_discounts.json`, `bill_no_charge.json`, `z_report_discounts.json` (real
  democafe payloads, generated in a rolled-back transaction).

## Kitchen notes (agent 0.5.0, 2026-10-17)

- KOT / ADD-ON / CANCEL `lines[].kitchen_note` is now up to **80** chars (kitchen-notes.md; the
  POS builds `Less spicy, No onion · for kid`). The agent prints all of it under the item, after
  the modifiers: `  > Less spicy, No onion - for kid`, wrapped, continuation rows indented under
  the note text (`    kid`). ASCII only: `·` prints as `-` (raster Malayalam is a follow-up).
  The note is cut at 80 server characters before transliteration, so nothing at the end is lost.
- The note now uses the item line size (`big_items` → double height, like modifiers); it was
  always normal size. `show_notes: false` still hides it.
- Table move slips (`kot_move`) print the moved line's note the same way (new
  `lines[].kitchen_note` key; payloads without it print as before).
- Agents < 0.5.0 keep printing the first 40 chars of a note (they cut it); upgrade so the kitchen
  sees the whole note.
- Fixture `kot_notes.json` (real democafe payload with a 30 and a 73 char note, generated in a
  rolled-back transaction).

## Packing charge (agent 0.5.0, 2026-10-17)

- Bill `packing_charge_amount` (packing-charge.md) → a `Packing charge   25.00` totals row right
  after the service charge (after the bill discount when there is no service charge), before
  `Taxable value`; only when > 0. Lines carry `packing_amount` but print no per-line row (the
  taxable value already includes it).
- Z / X report: sales `packing` → `Packing charge` row after `Service charge`, only when > 0
  (shops with packing off see no change; older snapshots have no key).
- Older agents ignore the keys: totals stay correct (taxable value and GST include packing), the
  bill just lacks the explanation row.
- Fixtures `bill_packing.json` (takeaway parcel: 2 biryani + fish curry + lime soda, 10 % bill
  discount, packing 25.00) and `z_report_packing.json` — real democafe payloads generated in a
  rolled-back transaction.

## Takeaway tokens (agent 0.5.0, 2026-10-17)

- KOT / ADD-ON / CANCEL and `kot_move` payloads carry `token_number` (int | null) and
  `token_label` ("Token 23" | ""), set only while the order is takeaway (takeaway-tokens.md).
  The agent prints `TOKEN 23` double size, bold, centred at the top of the slip: right after
  the station header (when shown), before the ADD-ON / CANCEL / TABLE MOVE banner. On a move
  slip it is the token of the ticket the lines are on now (none once it sits at a table).
- Bill payload carries the same keys (from the linked order): `TOKEN 23` under the header,
  right after the document title (TAX INVOICE / BILL OF SUPPLY / PRE-BILL), before the number.
- An explicit `token_label: ""` hides it (dine-in, or a takeaway shifted onto a table). A KOT
  with a token and a custom takeaway label prints the label as-is (`Parcel - Ali`), not
  `Table Parcel - Ali`.
- Older agents ignore the keys (the KOT still says TAKEAWAY); shops using tokens should run
  ≥ 0.5.0 so the kitchen and the guest see the number.
- Fixtures `kot_token.json`, `bill_token.json`, `kot_move_token.json` (real democafe payloads,
  generated in a rolled-back transaction).

## Supplier printer slips (2026-11-02)

- A supplier printer's slips are plain KOT / `kot_move` jobs (print-jobs.md § Supplier printer):
  every agent ≥ 0.4.0 prints them, header `SUPPLIER`, `SUPPLIER - NEW ITEMS` (+ ADD-ON) or
  `SUPPLIER - FULL ORDER`.
- A full-order cancel slip is `kot_type: "new"` with some rows `cancelled: true` (printed
  `X Lime soda  -1` + `** CANCELLED **`, as before). **Next build after 1.2.5:** Total Qty leaves
  those crossed rows out (`render.build_kot`), so it matches the tray; older apps count them.

## Copies (agent 0.7.0, 2026-10-18)

Superadmin sets copies per print kind for a shop (print-jobs.md § Copies); the server then adds
`copies` (1–3) to each original slip's payload.

- `copies` present → it wins: KOTs and table-move slips override `kot_layout.copies`; bills,
  credit notes and Z reports print that many full slips (each ends with its own cut). Absent →
  KOTs use `kot_layout.copies`, everything else prints once (agents < 0.7.0 behave like this
  always). Values are clamped 1–3; non-numbers / booleans are ignored.
- **Bill labels** (CGST Rule 48(2), invoices for services are issued in duplicate): with 2+ copies
  each bill gets one centred bold line under the banners — copy 1 `ORIGINAL FOR RECIPIENT`, copy 2
  `DUPLICATE FOR SUPPLIER`, copy 3 `EXTRA COPY`. One copy = no line (unchanged receipts).
- A payload with `is_duplicate: true` (reprint / demoted original) always prints **once** with the
  `** DUPLICATE **` banner and no copy line — the server never sends `copies` on those either.
- Drawer kicks ignore `copies`.

## Paper from superadmin (agent 0.8.0, 2026-10-24)

- The heartbeat response carries `paper_mm` (58 | 80 | null), set in Superadmin → shop → Printers.
  A value **wins** over `paper:` in config.yaml; null → config as before. Columns follow the paper
  (32 / 48) unless config has an explicit `cols:` (`AgentConfig.cols_override`). A change takes
  effect on the next job (no restart); the agent logs it once per change, ASCII so a non-UTF-8
  Windows console never chokes: `paper -> 80mm (from Superadmin), 48 cols` /
  `paper -> 58mm (from config), 32 cols`, and heartbeats again at once so superadmin sees it. A
  missing key (older server), another value (`"80"`, 72, `true`) or a failed heartbeat changes
  nothing.
- The heartbeat `meta` adds `paper_mm` = the paper the app is using now, so superadmin sees it.
- Test page, preview and status.json use the effective paper:
  - status.json adds `paper_mm`, `cols`, `paper_from: "superadmin" | "config"`.
  - `--test-page` / `--preview` take `--status-file <status.json>`: a Superadmin paper there is
    used (an explicit `cols:` still wins); otherwise config. `--width 58|80` overrides both. The Mac
    app passes its status.json to the test page; Windows `Test Print.bat` has no status file, so
    its test page uses config.yaml (or `--width`).
  - The test page prints `Paper 80mm - 48 columns` and a rule exactly that wide (it wraps or stops
    short when the setting does not match the roll).

## Compact bill (agent 0.9.0, 2026-10-24)

`build_bill` prints the short layout of `receipt.md` § Compact bill when the BILL payload has
`layout: "compact"` (every bill; `at_table` adds the `Table: T4` row). No new job kind or config. An older app prints the full
layout of the server-trimmed payload (no words, no intra-state place of supply, no inclusive legend,
no default footer). Fixtures `bill_compact_prebill` / `bill_compact` (quick bill) and
`bill_compact_table_prebill` / `bill_compact_table` (table T4) (tests `CompactBillTests`).

## Bill rows (agent 1.2.3, 2026-10-30)

`receipt.md` § Bill looks, both looks (Classic and Khamang style):

- **Heading row on every bill:** `Item | Qty | Rate | Amount` (Khamang said "Particulars").
  80 mm fixed 22/5/10/11 columns. 58 mm (**1.2.5**, 2026-10-31; was `Item | Qty | Amount`, no
  Rate): the columns fit the widest value, two spaces before the rate (`1  310.00`, never read as
  1310.00), one before the amount; the name gets the rest (about 13 letters) and the rest of a
  longer name prints on its own line(s) at the paper's width (`  mandhi (Quarter)`). The
  quantity sits on the item's own row; the old `2 x 160.00` second line is gone.
- **Total label `BILL AMOUNT`** in both looks (Classic said GRAND TOTAL), still double size. On
  58 mm the label prints double size on its own line too, the amount double size under it.
- **`waiter_name`** (server, "" = none): Khamang `WAITER    Ravi` (label normal, value bold)
  right under BILL NO / TABLE; Classic `Waiter: Ravi` after the table / date row.
- Item names come from the server with the size short name (`Chicken Biriyani (Q)`), so they
  fit the 80 mm name column (21 letters); an older server's `(Quarter)` still wraps.
- Tests `BillRowsTests` + the updated `CompactBillTests` / `BillLookTests`.

## Several printers (agent 0.10.0, 2026-10-25)

One print app drives **every printer of its computer**, any mix of USB / Bluetooth / WiFi /
Ethernet. Each printer is its own print app to MeelMate (own `agent_id`, own heartbeat, poll
and claim), so the server, Superadmin → shop → Printers (printer map, paper, copies) and the POS
pill need **no change**: a shop with three printers shows three printers.

**What a printer prints is set in Superadmin only** (decided 2026-10-25, same as § Printer map in
print-jobs.md). The app shows it read-only and picks up a change from the next heartbeat; shop
staff can't change it from the computer.

### config.yaml

```yaml
api_base: https://api.meelmate.in/api/v1
token: "<shop print token>"
agent_id: counter-mac          # this computer; the first printer uses it
poll_seconds: 1                # 1.2.2 (was 2); left out = 1
heartbeat_seconds: 10
printers:
  - id: counter                # local id (slug), unique in the file
    name: Counter printer      # shown in the app; sent as device_label (Superadmin / POS name)
    agent_id: counter-mac
    transport: usb
    usb: {vendor_id: 0x0456, product_id: 0x0808}
    cash_drawer: true
  - id: kitchen
    name: Kitchen printer
    agent_id: counter-mac-kitchen
    transport: network
    network: {host: 192.168.1.60, port: 9100}
    cash_drawer: false
    paper: 80
    enabled: true              # false = paused (its agent stops), not removed
```

- **Shared keys** (top level): `api_base`, `tenant_slug`, `token`, `poll_seconds`,
  `heartbeat_seconds`, `printer_check_seconds`, `branch` (a printer may set its own `branch`).
  Every other key is per printer (`transport`, `usb`, `bluetooth`, `network`, `paper`, `cols`,
  `print_qr`, `stations`, `cash_drawer`, `kot_layout`); a stray one at the top is ignored.
- **agent_id rule:** the first printer added takes the computer's `agent_id` (the row Connect
  already made); the next ones get `<computer>-<printer id>` (`counter-mac-kitchen`,
  `-kitchen-2` when taken). A printer keeps its `agent_id` for life (rename, new connection,
  pause), so Superadmin keeps its ticks. Ids are kept exactly (`_` allowed, as the server's slug).
- **Same printer twice** is refused (`usb:<vid>:<pid>`, `bt:<address>`, `net:<host>:<port>`).
- **Old file** (no `printers:`) still works everywhere as printer `main`. The Mac app moves it
  to `printers:` on its first 0.10.0 launch: the printer keys move into `printers[0]` with
  `id: main`, `agent_id` = the old one, a readable `name` (old generic labels such as
  `usb-printer` / `192.168.1.50:9100` become "USB printer" / "Network printer"). A connected app
  with no printer chosen gets `printers: []`. Other keys are kept.
- Helpers in `config.py`: `load_config(path, printer_id)`, `printer_entries`,
  `enabled_printers`, `with_printers_list`, `add_printer`, `update_printer`, `remove_printer`,
  `printer_signature`, `printer_key`.

### One agent child per printer

`app_support.Fleet` (shared with the Windows app) keeps one `AgentSupervisor` per enabled
printer: `sync(raw)` starts new printers, stops removed / paused ones and restarts **only** the
printers whose settings changed (a new token or server restarts all). A stuck printer (a
Bluetooth open that hangs) blocks and restarts only itself. Per printer:
`<support>/status/<id>.json` and `<logs>/printer-<id>.log` (rotated at each child start over
5 MB, one `.1` kept, and `<logs>/restarted-<id>.json` after a freeze / crash since 1.2.6:
§ Freeze-proof USB + log upload).

Heartbeat `meta` adds `printer_id` and `computer` (host name), so Superadmin can group printers
by computer. `status.json` adds `printer_id` and `name`.

### CLI

```bash
python -m meelmate_print --list-printers -c config.yaml           # [{id, name, agent_id, transport, key, enabled}]
python -m meelmate_print --run --printer kitchen -c config.yaml    # that printer's agent loop
python -m meelmate_print --test-page --printer kitchen -c config.yaml
python -m meelmate_print --virtual-printer 9101 --virtual-out /tmp/vp   # pretend LAN printer
```

`--run` / `--test-page` / `--probe` / `--once` need `--printer` when the file has more than one
enabled printer (one = that one). `--preview` never does.

### Pretend printer (testing without hardware)

`--virtual-printer [HOST:]PORT` listens like a WiFi / Ethernet ESC/POS printer and saves each slip
as text (`NNN-HHMMSS.txt`, raw bytes in `.bin`): cuts print as `~~~`, drawer kicks as
`[OPEN DRAWER pin 2]`, QR codes as `[QR <data>]`. Point a printer at `127.0.0.1:<port>`
(`transport: network`). Verified 2026-10-25 against the local API: three pretend printers
(counter / kitchen / bar) in one config, printer map Bills + drawer → counter, KOT → kitchen,
KOT section Bar → bar; one order printed the food KOT on the kitchen printer, the drink KOT on
the bar printer, the tax invoice (80 mm) and the drawer kick on the counter printer.

### Mac app (0.10.0)

Looked the same as 0.9.0 (Printer ▸ acted on the first printer). Replaced in 0.11.0 by the menu and
Printers window below.

## Printers window (agent 0.11.0, 2026-10-25)

### Menu bar (Mac)

```
MeelMate Print 0.11.0
Connected · Nut.Mug
──────────
● Counter printer — Bills, Cash drawer     ▸  Online · USB · 0456:0808 / Last: … / Print test page / Pause / Printer settings…
● Kitchen printer — KOT                    ▸
● Bar printer — KOT: Bar                   ▸  (amber dot: printer is off)
⚠︎ Several printers print everything — ask MeelMate to set them   (only when 2+ are catch-all)
──────────
Printers…   Add printer…   Connect to MeelMate…
──────────
Open at login · Show log · Quit
```

The menu is rebuilt each time it opens (`menuNeedsUpdate:`); the icon dot = the worst enabled
printer (red > amber > grey > green; amber when connected with no printer). Text comes from
`app_api.menu_summary(state)` (shared with the Windows tray). "Print test page" on a running
printer is printed by its agent (below) and the app shows the result when it comes back (≤ 30 s).
"Pause" asks first when the printer prints something.

### Printers window

`meelmate_print/ui/printers.html` (one page, no build step) in a WKWebView (Mac, `mac_window.py`)
or pywebview (Windows, later). Opened in a plain browser it runs on sample data (demo mode).
Pages:

- **Printers:** one card per printer: dot + name + status, connection · paper ("80 mm (set by
  MeelMate)" when Superadmin set it), **Prints** chips read-only (from the heartbeat:
  "Waiting for MeelMate…" until the first one, "Nothing yet — MeelMate support sets this" for
  `[]`, amber "Everything (not set up yet)" for catch-all), last job / last test page. Buttons:
  Test page · Settings (paper unless Superadmin set it, UPI QR on/off, cutter full / partial /
  none, extra paper before the cut 0–8 lines) · Rename · Replace · Pause / Resume · Remove (says
  which slips will fail when the printer prints something). Banners: can't reach MeelMate (all
  printers fail), several catch-all printers.
- **Add printer:** 1. Find: tabs USB · Bluetooth · WiFi / Ethernet · Mac printer (Windows printer on
  Windows), each searches on open
  (`--discover`), printers first, "Other devices" folded, already-added ones disabled
  ("already added as Counter printer"), WiFi also "Use this IP". 2. Test page on the new
  printer (+ paper 58 / 80) → "Did it print?" (No → tips) or Skip. 3. Name → Save. New printers
  get `cash_drawer: true` (the drawer is routed by Superadmin's tick).
- **Replace:** same steps 1–2, then the printer keeps its id, name and `agent_id` (Superadmin
  keeps its ticks); the old connection block is dropped.
- **Connect:** server, shop print token (empty = keep), this computer's name → heartbeat check →
  `printers: []` kept/created. Opens by itself when the app has no token. A successful Connect
  turns on start at login once (`on_connected`); the menu's Open at login can turn it off and
  later printer changes don't turn it back on.

The page refreshes every 2 s on the printers list and never redraws while someone is typing.

### Bridge and actions (`app_api.PrintersApi`)

JS `api(method, params)` → Mac: `webkit.messageHandlers.mm.postMessage(JSON)` →
`PrintersApi.call` → `window.mmResolve(id, {ok, data | error})`; Windows: `pywebview.api.call`.
`connect`, `discover`, `test_new`, `test_page` run off the main thread. Methods: `state`,
`connect`, `discover(kind)`, `parse_address(text)`, `test_new(choice, paper)`,
`add(choice, name, paper)`, `rename`, `settings(id, paper?, print_qr?, cut?, feed_before_cut?)`
(anything else → error: what a printer prints, cash drawer and stations are not settable here),
`pause`, `resume`, `remove`, `replace(id, choice)`, `test_page(id)`, `open_log`, `hello`.
Config writes call `on_change` → the app re-syncs its `Fleet` on the main thread (only the
changed printer restarts).

### Test page on a running printer

The running agent holds the USB / Bluetooth link, so the app does not stop it: it creates
`status/<id>.test`; the agent prints the test page (with the printer's name, the transport label
and the effective paper) on its next loop, deletes the file and writes `last_test: {at, ok, error}`
to its status file. A paused printer (no agent) or a new one (`test_new`, temp one-printer config)
uses the `--test-page` helper.

### Heartbeat `prints`

The agent keeps the heartbeat response's `prints` (print-jobs.md § API) and `routing` and writes
them to its status file (`prints: null` until the first answer). A server without `prints`
(older than 2026-10-25) → the agent works it out from the same response's `routing` /
`stations` / `prints_nothing` (`prints_from_agent_row`; no "Cash drawer" label, that needs the
branch setting). Superadmin's change shows in the
app at the next heartbeat (≤ `heartbeat_seconds`), no restart.

### Finding printers (`discovery.py`, `--discover usb|bluetooth|network|system`)

- **USB:** pyusb (bundled libusb): printer-class interfaces (7) and known receipt-printer vendors
  (HOIN / Food Chow 0456, Winbond / Xprinter 0416, Epson 04b8, Star 0519, SNBC 154f, Custom 0dd4,
  Citizen 1d90, Bixolon 1504, Rongta 0fe6, Gainscha 6868, Sewoo 0525, GD32 28e9) are `likely`; HID,
  hubs, audio / video / storage and Apple's own devices are skipped; anything else is listed as
  "Other devices". Two identical printers on one computer show once (serial numbers: later).
- **Bluetooth (Mac):** paired devices (IOBluetooth), Imaging class or "print" in the name first.
- **WiFi / Ethernet:** this computer's /24 network(s) on port 9100, 64 parallel connects,
  0.35 s timeout (≈ 1.6 s); this computer itself is included ("(this computer)": pretend printers).

### Mac printer (agent 1.0.0, `transport: cups`)

For a receipt printer that only works through its Mac driver: a printer added in System Settings
→ Printers & Scanners. Add printer → **Mac printer** tab lists the CUPS queues (`lpstat -v` +
`lpoptions`: name, make and model, URI scheme; usb / socket / serial or receipt words first, AirPrint
office printers under "Other devices"). Config: `cups: {queue: XP_80C, timeout: 20}`; key
`cups:<queue>`. Don't add the same printer from the USB tab too (the window says so).

`write` sends the ESC/POS bytes raw (`lp -d QUEUE -o raw -t MeelMate`, stdin) and **waits for
CUPS to say the job completed** (`lpstat -o` until the job leaves the queue, then
`lpstat -W completed`): CUPS accepts jobs for a printer that is off, so "accepted" is not
"printed". A paused queue (`lpstat -p … disabled` + CUPS's reason), a stopped job or no finish
within `timeout` (20 s) **cancels the job** (it must not print late, or twice after Retry) and
fails the slip. lp / lpstat run with `LC_ALL=C` (English messages whatever the Mac's language).
Probe = `lpstat -p QUEUE` (idle / printing = online). Test page label `MAC PRINTER TEST OK`.
The Windows twin is the spooler transport (`transport: windows`, windows/PLAN.md Phase 1).

### Cutter (per printer)

`cut: full | partial | none` (`GS V 0` / `GS V 1` / feed only) and `feed_before_cut: 0–8` extra
lines before each cut; defaults give exactly the old bytes. Applies to jobs and test pages.

## Windows app (agent 1.1.0, 2026-10-25)

Same core, same Printers window (`ui/printers.html`, `app_api.PrintersApi`) and the same one-agent-
per-printer `Fleet` as the Mac app; written on the Mac, built and tested on Windows by GitHub
Actions (`.github/workflows/print-app-windows.yml`: shared tests on Windows → PyInstaller onedir
`MeelMatePrint.exe` → Inno Setup `MeelMate-Print-Setup-<version>.exe`, artifact
`MeelMate-Print-Windows`). Install guide: `print-agent/windows/README.md`.

| Piece | Windows | File |
|---|---|---|
| Tray | pystray icon (green / amber / red dot), menu = `menu_summary`: one line per printer (● online, ⚠ off, ⏸ paused) with status / last slip / Print test page / Pause / Printer settings…, warning line, Printers… (default on click), Add printer…, Connect…, Start with Windows ✓, Open log folder, Quit. Notification when a printer goes off (≤ 1 per printer per 5 min) and when a test page comes back | `win_app.py` |
| Window | pywebview (WebView2) on the same page; `js_api` `Bridge.call` → `PrintersApi.call`; the page waits for `pywebviewready` (1.5 s, else demo). Closing hides it; the app keeps printing | `win_app.py`, `ui/printers.html` |
| Threads | main = pywebview; tray = pystray; worker = `Fleet.poll` + tray refresh every 1 s; config changes from the window are queued to the worker (only it starts / stops agents) | `win_app.py` |
| Agents | same exe `--run --printer <id> --app-name win`, `CREATE_NO_WINDOW`, in a **Job Object** with KILL_ON_JOB_CLOSE (a dead app takes its agents with it; `getppid` can't tell on Windows) | `win_support.py` |
| Files | `%LOCALAPPDATA%\MeelMate Print\` `config.yaml`, `status\<id>.json`, `logs\print-agent.log` + `printer-<id>.log` (`MEELMATE_PRINT_HOME` for tests) | `win_support.py` |
| Start with Windows | `HKCU\…\Run\MeelMate Print` = `"<exe>"`, set once after Connect, toggled in the tray, removed by the uninstaller | `win_support.py`, `installer.iss` |
| One copy | named mutex `Local\MeelMatePrint`; a second start says "already running" | `win_support.py` |
| No sleep (1.2.6) | `SetThreadExecutionState(ES_CONTINUOUS \| ES_SYSTEM_REQUIRED)` from the main thread while the app runs (the screen may still turn off) | `win_support.keep_awake`, `win_app.py` |
| Old build | the ≤ 0.9 command-line build's Task Scheduler job `MeelMatePrint` is deleted on start | `win_support.py` |

Transports (the config is the same as on the Mac, so a printer entry means the same printer):

- **USB** (`transport: usb`, `usb: {vendor_id, product_id}`) → `win_usbprint_transport`: Windows'
  own printer-class driver (usbprint.sys), no Zadig / WinUSB; SetupAPI lists
  `GUID_DEVINTERFACE_USBPRINT` paths (`vid_XXXX&pid_YYYY`), write = CreateFile + WriteFile in 4 KB
  chunks, **each within `usb.write_timeout` (10 s) since 1.2.6** (overlapped I/O, cancelled on
  timeout: § Freeze-proof USB + log upload). Probe = device listed + LPT status byte (warning
  only). Add printer names it from the IEEE 1284 id (`MFG` + `MDL`, `CMD: ESC/POS`).
- **Bluetooth** (`transport: bluetooth`, `bluetooth: {method: com, address}`) →
  `win_bluetooth_transport`: the paired printer's outgoing COM port, found by **address** at each
  open (pyserial `list_ports`, hwid `…&6632D885FB52_…`; incoming `000000000000` ports skipped);
  name from `HKLM\…\BTHPORT\Parameters\Devices\<addr>\Name`. 512-byte chunks. A Mac entry
  (`method: rfcomm`) prints through the COM port too; `method: socket` = Python RFCOMM socket.
  Probe = paired + COM port present (the port is not opened every 30 s).
- **Windows printer** (`transport: windows`, `windows: {printer, timeout: 20, datatype: RAW}`) →
  `win_spooler_transport` (pywin32): RAW job (XPS_PASS when the driver refuses RAW), then
  **wait until the job leaves the queue**; job error / offline / paper out / paused printer / no
  finish within `timeout` deletes the job (`SetJob … JOB_CONTROL_DELETE`) and fails the slip.
  Add printer → "Windows printer" tab lists Settings printers (PDF / XPS / OneNote / Fax left out;
  USB / COM ports and receipt words first).
- **WiFi / Ethernet**, pretend printers, test page on a running printer, heartbeat `prints`: shared.

Not yet: code signing (SmartScreen "More info → Run anyway"), BLE-only printers, a WebView2
bootstrapper in the installer (Windows 10 / 11 already have the runtime).

## Sales statement (agent 1.3.0, 2026-11-15)

- New job kind `sales_statement` (reporting.md § Print on bill printer): Reports › Print › **Print
  on bill printer**. 1.3.0 lists it in `kinds=`; the server only queues it when a bill printer's
  app reports ≥ 1.3.0 (`SALES_STATEMENT_AGENT_VERSION`), else the web keeps browser Print now.
- `render.build_sales_statement(p)`: shop, branch, SALES STATEMENT, period lines, "Printed …",
  each section (heading upper-case, label / value rows, strong = bold), ITEMS SOLD (name + "qty x
  amount" on one row when it fits, else the name alone then the right-aligned qty / amount), note,
  footer. Fallback by `payload.doc`. Tray label "Sales statement". 1.3.0 also carries 1.2.9
  (parcel name / phone).

## Expense vouchers (agent 1.2.8, 2026-11-15)

- New job kind `expense_voucher` (expenses.md § Voucher). 1.2.8 lists it in `kinds=` on every
  poll (`config.job_kinds()`), so the server's gate (`EXPENSE_VOUCHER_AGENT_VERSION = 1.2.8`)
  opens by itself once a print app that takes the branch's bills heartbeats 1.2.8.
- `render.build_expense_voucher(p)`: shop name (tall, centred), address, rule, `title`
  (EXPENSE VOUCHER / SALARY VOUCHER, tall), `COPY` when `is_copy`, `** CANCELLED **` + reason when
  `cancelled`, rule, the server's `rows` label-left / value-right (empty values skipped), rule,
  **AMOUNT** double size (same as BILL AMOUNT), rule, `footer` lines with a blank line before
  "Received". No `rows` / `footer` → built from the named fields. Nothing is computed. One copy,
  no logo, no buzzer. Malayalam (`type_ml`) is browser-only; other non-ASCII prints as `?`.
- A kind the build does not know but with `payload.doc == "expense_voucher"` still prints as a
  voucher. Tray / log label: "Expense voucher V-0007" / "Salary voucher V-0008".
- Older apps (1.2.5 / 1.2.7) never ask for the kind, so nothing changes for them: the web prints
  the voucher in the browser.

## Rendering (agent 0.5.0)

`meelmate_print/render.py` builds a small op list (`Doc`) per job, then writes it as ESC/POS
bytes (`to_escpos`) or a plain-text preview (`to_text`). It prints **only server values**
(never computes tax).

| Job kind | Layout |
|---|---|
| `bill` | Rule 46 bill from `receipt.md`: DUPLICATE / VOID banner, supplier (trade + legal name, address, state + code, phone, GSTIN), title (TAX INVOICE / BILL OF SUPPLY / PRE-BILL), `TOKEN 23` (takeaway, double size — 0.5.0), number (never `OPEN-…`), date, table/order, place of supply, buyer (B2B), lines (SAC once if uniform, else per line + GST %; modifiers as `  + Name` rows, `(price)` when > 0 — 0.5.0; item adjustment row `  Complimentary (reason)  -amount` — 0.5.0), subtotal, item discounts / complimentary (0.5.0), discount + reason, "Service charge (voluntary)", "Packing charge" (0.5.0, when > 0), taxable value, per-rate CGST/SGST or IGST table, total GST, round off, BILL AMOUNT (bold, double size; GRAND TOTAL before 1.2.3), amount in words, payments, balance due, UPI QR (open bills), composition legend, "Reverse charge: No", FSSAI, footer |
| `credit_note` | DUPLICATE, supplier, CREDIT NOTE, CN no / date, against invoice + date, buyer, reason, refund method, lines (taxable; modifiers like the bill), tax reversal table, CREDIT TOTAL, issued / approved by, signature |
| `z_report` | Z REPORT #n (X when not closed), business date, opened/closed, sales (bill / item discounts, complimentary, packing charge when > 0 — 0.5.0), GST by rate, payments, refunds, voids, cash drawer (expected / counted / variance / denominations), pay-in/out, open bills, force-close, signature |
| `kot` | station header (double size, e.g. `BAR`; `show_station`), `TOKEN 23` (takeaway, double size — 0.5.0), ADD-ON / CANCEL KOT banner, `Kot No <order>-<seq>` + time, tall table, items + qty (cancel = `-qty`; `big_items` = double height), modifiers `  + Name` under the item (max 12 × 40, item size, also on CANCEL — 0.5.0), seat (`show_seat`), kitchen note `  > note` (≤ 80 wrapped, item size — 0.5.0; `show_notes`), reason; `copies` 1–3 |
| `kot_move` | station header, `TOKEN 23` (lines now on a takeaway ticket — 0.5.0), `** TABLE MOVE **`, `T3 -> T5` (double size), `Kot No <order>` + time, `Now on <ticket>` (move lines), items + qty + seat + modifiers + kitchen note, `Moved Qty`, `Deliver to T5 - do not cook again`; station `kot_layout` applies (0.5.0) |
| `drawer_kick` | no paper: `ESC p` pulse only. Preview prints `[OPEN DRAWER pin 2 100/500ms]` + why (cash payment / no sale + reason) |

- **Columns:** 58 mm = 32, 80 mm = 48 (`paper:` in config; `cols:` overrides, e.g. 42).
  Every line is wrapped/padded to fit (tests assert it).
- **UPI QR:** native ESC/POS QR (`GS ( k`: model 2, module 5/6, ECC M). The VPA and amount
  always print as text below it, so a printer without QR support still lets the guest pay.
  Set `print_qr: false` if a printer prints junk for the QR command.
- **Text:** ASCII only. Dashes/quotes/₹ are transliterated; other scripts print `?`.
  Malayalam needs raster images (follow-up).
- **Back-compat:** payloads without the GST keys (no `supplier` / `tax_summary`) print the
  old layout field by field. Unknown kinds print a short "Unknown job kind — update" slip.

### Preview (no printer)

```bash
cd print-agent/core
python -m meelmate_print --preview tests/fixtures/bill_gst.json --width 58
python -m meelmate_print.preview payload.json --width 80 --escpos out.bin   # raw bytes too
```

Accepts a full PrintJob, an API envelope (`{"data": …}`) or a bare payload (kind guessed,
or `--kind bill|kot|kot_move|credit_note|z_report|drawer_kick`). Works in the built binary too.
`--config config.yaml` (or the agent's own config with `python -m meelmate_print --preview`)
applies its per-station `kot_layout`.

### Tests

```bash
cd print-agent/core && python3 -m unittest discover -s tests -v
```

Fixtures in `tests/fixtures/` are real democafe payloads (GST, IGST override, composition,
duplicate, pre-bill with UPI, credit note, Z report, KOT new/add-on/cancel, station KOT `kot_bar`,
modifiers `kot_modifiers` / `bill_modifiers`, table moves `kot_move` / `kot_move_bar`,
item discounts / complimentary `bill_line_discounts` / `bill_no_charge` / `z_report_discounts`,
drawer kicks `drawer_cash` / `drawer_no_sale`). Stdlib only (config tests skip without PyYAML).

## Config (`config.yaml`; several printers: § Several printers)

```yaml
api_base: https://api.meelmate.in/api/v1
token: "<shop print_agent_token>"   # from Superadmin → Printer — identifies the shop
tenant_slug: ""                     # optional (token is enough)
agent_id: cafe-main
device_label: foodchow-auto
paper: 58          # 58 (32 cols) | 80 (48 cols, Font A); optional cols: 42
print_qr: true     # native ESC/POS QR for UPI on open bills
stations: []       # 0.4.0 — see "Stations, claim and drawer"
cash_drawer: true
…
```

Agent sends `Authorization: PrintAgent <token>`. `X-Tenant-Slug` is optional. Rotate only from Superadmin → Printer.

## Mac app (agent 0.6.0, 2026-10-17)

`MeelMate Print.app` is a **menu-bar app** (printer icon top right, no Dock icon). It replaces
the AppleScript launcher: no Terminal, no yaml editing, Bluetooth built in.

**Install (café):** open `MeelMate-Print-0.6.0.dmg` → drag to Applications → open it
(first time: right-click → Open, it is not notarised yet) → **Connect to MeelMate** (paste
the shop print token from Superadmin → Printer) → **Printer ▸** pick the paired Bluetooth
printer → allow Bluetooth → test page prints. From then on it starts at login.

The moment Connect succeeds the app heartbeats, so Admin → Printer and the POS pill show it
**live** — before any printer is chosen (`printer_status: unknown`).

### Processes

| Process | What | Why |
|---|---|---|
| App (`MeelMate Print`) | Menu bar + dialogs (AppKit). Starts the agent and restarts it on exit (backoff 2 → 5 → 10 → 30 s) | UI never blocks on Bluetooth |
| Agent (same binary, `--run --status-file …`) | Existing poll → print → ack → heartbeat loop, on its own main thread | IOBluetooth needs a run loop; a Bluetooth crash (exit 134) never takes the menu down |
| Helper (same binary, `--list-bluetooth`, `--test-page`) | One-shot child | Same reason |

Children are spawned by the app, so macOS asks for Bluetooth **once, for "MeelMate Print"**
(`NSBluetoothAlwaysUsageDescription` in Info.plist). One app per Mac (lock file); opening it
again says it is already running.

### Files

| Path | What |
|---|---|
| `~/Library/Application Support/MeelMate Print/config.yaml` | Same keys as the CLI config. Written by the menu. First launch copies `Contents/Resources/config.yaml` if the build baked one in (`build.sh --bake-config`) |
| `~/Library/Application Support/MeelMate Print/status/<printer id>.json` | Agent → app status per printer, rewritten atomically each loop (below; `status.json` before 0.10.0) |
| `~/Library/Logs/MeelMate/print-agent.log` + `printer-<id>.log` | App log + one log per printer (menu → Show log opens the folder; one shared log before 0.10.0) |
| `~/Library/LaunchAgents/com.meelmate.print.plist` | Open at login: runs the app, `KeepAlive` on crash only. Same label as the old AppleScript agent, so installing 0.6.0 replaces it (one agent per Mac) |

### Menu

```
[printer icon + dot]           green = printer online · amber = printer offline · red = not connected
  Connected · Democafe          | Not connected — <error>
  Printer online · BlueTooth Printer   | Printer offline — <reason> | No printer chosen
  Last: KOT 3 · Kitchen printed 7:42 PM
  ─────
  Print test page
  Printer ▸   <paired Bluetooth printers> · USB printer · Network printer… · Refresh list
  Connect to MeelMate…          (server + token + this Mac's agent name)
  ─────
  Open at login  ✓
  Show log
  Quit MeelMate Print
```

### status.json (agent → app)

```
{
  version: "0.6.0", pid: int, updated_at: ISO,
  state: "starting" | "running" | "stopped" | "error",  error: string,
  api_ok: bool, api_error: string, shop: { name, slug } | null,       # from the heartbeat response
  printer_status: "online" | "offline" | "unknown", printer_name: string,
  printer_error: string, printer_checked_at: ISO | null,
  printer_warning: string,                                             # 1.2.6: "Paper out?" while online, "" = none
  paper_sensor: "near_end" | "ok" | "out" | "no_answer",              # 1.2.6: DLE EOT 4
  paper: PaperState | null, capabilities: {…} | null,                 # 1.2.6: heartbeat response / printer check
  check: { nonce, step, ok, error, at, sensors?, self_check? } | null, # 1.2.6: last printer check step
  backup_route, route_ok: { main, backup }, self_check: { at, ok, problems } | null,   # 1.2.7
  kot_buzzer: bool, reprint_last_enabled: bool, last_bill: { job_id, label, at } | null,
  last_reprint: { at, ok, error } | null, setup: Setup | null,          # 1.2.7
  last_job: { id, kind, label: "KOT 3 · Kitchen", status: "printed" | "failed", at: ISO, error } | null,
  paper_mm: 58 | 80, cols: int, paper_from: "superadmin" | "config"   # 0.8.0: what jobs print on now
}
```

The app treats a status file older than 90 s (`STALE_STATUS_SECONDS`) as a hung agent and restarts it.
Since 1.2.6 a child that does not exit within 2 s of the kill is set aside and a new one starts
anyway (§ Freeze-proof USB + log upload).

### Printer check (`printer_status`, all transports)

Every transport has `probe() -> (ok, detail)`; the loop calls it every `printer_check_seconds`
(default **15** since 1.2.4, was 30; yaml) while idle and sends the result in the next heartbeat
(print-jobs.md § Printer status). A job's outcome also sets it (printed → online; transport
error → offline).

**1.2.2:** while the printer is `offline` the loop checks it every 3 s (`OFFLINE_CHECK_SECONDS`,
never slower than `printer_check_seconds`; 0 still means no checks), and a change sends a
heartbeat at once, so a printer switched back on shows online in about 3 s (was up to 30 s).
Once online it goes back to every `printer_check_seconds`. A slip that failed while it was off
is not printed by itself: the cashier taps Retry (a slip never prints late).

**1.2.4 (2026-10-30):** the offline re-check is every **2 s** (`OFFLINE_CHECK_SECONDS`), the
online check every **15 s**. Apps before 1.2.4 wrote `printer_check_seconds: 30` into config.yaml
on Connect, so a saved `30` (or missing) loads as 15; 0 (no checks) and any other value are kept.
Connect no longer writes `printer_check_seconds`.

Known gap (Mac + Bluetooth `rfcomm` only, deferred until a printer is at hand): a check of a
switched-off printer blocks the loop ~21 s (macOS `openConnection()` waits ~16 s before it
answers `0xe00002d6` timeout, then the 5 s wait), and a job's connect ~24 s (8 s wait). Windows,
USB and LAN checks take ≤ 3 s. Fix ideas: a shorter page timeout
(`openConnection:withPageTimeout:`), or the check on its own thread.

### Offline printer (1.2.4, 2026-10-30)

A job that arrives while `printer_status` is `offline` fails **at once**, without touching the
printer: ack `failed` (never `printing`), `error_message` "Printer offline: `<printer_error>`
Not printed - reprint when the printer is on." (`offline_job_error`). Before, the app tried
every job anyway (a Mac Bluetooth slip took 24 s to fail). The POS shows **NOT PRINTED** within
a poll (quick-bill.md § Pre-bill slip; KOT chip `Not printed`). The printer is re-checked every
2 s, and the next job after it is back prints; the failed one is only printed by Reprint / Retry.
A test page from the app still tries the printer. An app with no printer chosen (`unknown`)
does not poll, as before.

### Job poll (1.2.2)

The loop asks `GET /print-jobs/` every `poll_seconds`, default **1 s** (was 2 s), and 0.3 s
after a poll that returned jobs. Apps before 1.2.2 wrote `poll_seconds: 2` into config.yaml on
Connect, so a saved `2` (or 0 / missing) loads as 1; any other value is kept. Connect no longer
writes `poll_seconds`.

| Transport | Check |
|---|---|
| `bluetooth` `rfcomm` | device paired → `isConnected()`, else `openConnection()` (≤ 5 s) then close it again |
| `bluetooth` `file` | `blueutil --is-connected` when `address` is set, else the cu node exists |
| `usb` | pyusb finds `vendor_id:product_id` |
| `network` | TCP connect `host:port` (≤ 3 s) |
| `auto` | first of usb → bluetooth → network that answers |
| `dry-run` | always online |

The run loop **no longer exits** when the printer cannot be opened at start: it heartbeats
`offline` with the reason and keeps polling (a job then fails with the transport error, and the
POS shows "Not printed" + Retry).

### CLI (also inside the app binary)

```bash
python -m meelmate_print --run --status-file /tmp/status.json   # loop + status file (what the app runs)
python -m meelmate_print --probe            # check the printer once, print online/offline + reason
python -m meelmate_print --list-bluetooth   # paired devices as JSON [{address, name, connected}]
```

`python -m meelmate_print` with no flag still runs the loop (unchanged for Terminal / Windows).

## Distribution

| Folder | Status |
|--------|--------|
| `print-agent/core/` | Shared `meelmate_print` code + tests (0.10.0; was `macos/meelmate_print`) |
| `print-agent/macos/` | Active — `./build.sh` → `dist/MeelMate-Print-<version>.dmg` (+ `.zip`), builds from `../core` |
| `print-agent/windows/` | Windows app 1.1.0 (tray + Printers window + installer), built by GitHub Actions: `print-agent/windows/README.md` |

Cafe UX: Mac **MeelMate Print.app** (menu bar). Build: `print-agent/macos/build.sh`
(generic build, setup in the app; `--bake-config` puts `config.yaml` with its token inside the
app for one shop — never share that build).

Zip the folder for cafes. Heartbeat: agent POSTs every `heartbeat_seconds`; Admin UI **Printer** nav + topbar badge (`GET .../print-jobs/agents/` → `is_online`, live if `last_seen` within ~45s).

### Bluetooth pairing (macOS)

Same idea as jubail Linux (`rfcomm bind` → raw write to `/dev/rfcomm0`), adapted for macOS:

1. **Unplug USB** — `transport: auto` prefers USB when the cable is present.
2. Pair in System Settings → Bluetooth; PIN **1234**.
3. Confirm serial node: `ls /dev/cu.*` → often `cu.BlueToothPrinter`.
4. Set `bluetooth.address` from `blueutil --paired` (agent disconnect+reconnects each job).
5. Stop any other process holding the cu port before re-pairing.

**Write path (jubail-style):** `open(port, 'wb')` → write ESC/POS → flush. **No pyserial / baud** (baud is ignored).

**Ghost write:** `/dev/cu.*` can accept `write()` while unlinked. Agent requires `blueutil --is-connected == 1` when address is set.

Paper blank with `linked=True`: flip thermal roll; or use USB / WiFi `:9100`.

#### `method: rfcomm` (agent 0.5.1) — when `/dev/cu.*` prints nothing

On recent macOS the cu node can swallow every byte even while `blueutil --is-connected`
is `1` (seen 2026-10-17 on a generic "BlueTooth Printer": ACL link up, nothing printed,
job acked `printed`). `method: rfcomm` skips the cu node and opens the printer's SPP
(RFCOMM) channel through IOBluetooth: connect → SDP lookup (or `channel`) → open channel →
`writeSync` in MTU chunks → close. Every step returns a status, so a dead link **fails the
job** instead of acking a blank slip.

```yaml
bluetooth:
  method: rfcomm              # file (default, cu node) | rfcomm (IOBluetooth)
  address: "66:32:D8:85:FB:52"  # required for rfcomm (blueutil --paired)
  channel: 0                  # RFCOMM channel; 0 = look it up via SDP
  drain_seconds: 1.0          # wait after the last chunk before closing
```

- Needs `pyobjc-framework-IOBluetooth` (Python ≥ 3.10; in `requirements.txt`) and
  **Bluetooth permission for the process that runs the agent** (System Settings → Privacy &
  Security → Bluetooth). Without permission macOS aborts the process (exit 134), so it is
  opt-in; `file` stays the default. `port` / `force_reconnect` / `settle_seconds` are ignored.
- The Mac app (0.6.0, below) ships IOBluetooth and a Bluetooth usage string, and writes
  `method: rfcomm` when a Bluetooth printer is picked from its menu.

### WiFi / LAN (jubail `:9100`)

If Food Chow is on cafe WiFi:

```yaml
transport: network   # or auto (fallback after USB/BT)
network:
  host: 192.168.1.50
  port: 9100
```

```bash
python -m meelmate_print --transport network --test-page
```

## Run

```bash
cd print-agent/core
source ../macos/.venv-brew/bin/activate   # or create venv — see README.md
python -m meelmate_print --transport usb
```

### CLI overrides

```bash
python -m meelmate_print --transport usb --test-page
python -m meelmate_print --transport bluetooth --test-page
```

`--preview JSON [--width 58|80]` renders a job as plain text (no API, no printer).

`--test-page` prints local ESC/POS (no API).

## Client distribution

| Phase | What |
|---|---|
| **1a (landed)** | `print-agent/macos/build.sh` → `MeelMate-Print-Mac.zip` |
| **1b** | Windows: `print-agent/windows/build.ps1` when needed |
| **2** | Optional `.pkg` / InnoSetup later |

**Not** browser print for kitchen/bill ESC/POS (no USB from web). Browser receipt stays preview/backup.

Bundled app needs: libusb (USB) on each OS; Windows may need Zadig WinUSB once; macOS may need notarization for Gatekeeper.

Lab: `cd print-agent/core && python -m meelmate_print`. Production: cafe `.app` / zip.

## Out of this slice

- Malayalam / non-Latin text as raster (`GS v 0`) images (Phase 3 i18n)
- Notarised macOS app (needs an Apple developer account; ad-hoc signed today)
- ~~Category → station routing (one KOT per station) + fallback printer~~ (0.4.0)
- ~~Cash drawer kick (`ESC p`) on cash payment~~ (0.4.0)
- CANCEL KOT for partial void (fired line qty reduced)
- Printing X reports / Z reprints from the agent (only day close enqueues a Z job)

- Named yaml profiles (`foodchow_h58`, `generic_escpos_80mm`)
- ~~One agent driving several physical printers~~ (0.10.0: one app, one agent child per printer — § Several printers)
- BLE-only printers without SPP `/dev/cu.*` (macOS)
- Windows RFCOMM / signed installers + CI release artifacts

## Freeze-proof USB + log upload (agent 1.2.6, 2026-11-10)

**Shipped as part of 1.2.7** (one build tested 2026-11-10 night: `AGENT_VERSION = "1.2.7"`;
§ 1.2.7 extras below). "1.2.6" in this section names the work, not a separate release.

Why: mazak (Windows counter, direct USB 4b43:3830, app 1.2.5) lost 28 bills in 8 min on 9 Nov
("Timed out after 5s waiting for printer (print app offline)"); only a PC restart fixed it.
Causes: (A) `win_usbprint_transport` called `WriteFile` synchronously, so a printer that stopped
taking data (paper out, cover open, half-dead USB) blocked it for ever, and check / poll / print
share one loop, so the agent went silent; (B) the supervisor's `kill(); wait(timeout=2)` raised
`TimeoutExpired` for a process stuck in a kernel USB call, the worker swallowed it, `proc` kept
pointing at the stuck child and no new child was ever started; (C) the probe only checked that
the device is listed; (D) `printer-<id>.log` never rotated. Server side: print-jobs.md § Print
app log + printer trouble.

### USB write with a time limit (Windows, `win_usbprint_transport`)

- `CreateFileW(..., FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OVERLAPPED)`. Each `WriteFile` (4 KB chunk)
  and `DeviceIoControl` gets an `OVERLAPPED` + manual-reset event and `WaitForSingleObject(event,
  timeout)`. Timeout → `CancelIoEx` → wait ≤ 2 s for the cancel (`GetOverlappedResult(wait)`), then
  `UsbPrintTimeout` (a `UsbPrintError`): **"Printer not responding for 10 s. Check paper and cover,
  then reprint."** If the I/O finished just before the cancel it counts as written. A driver that
  ignores the cancel for 2 s: the buffers are kept alive (`_Win32.stuck`), never freed, and we
  still raise. The printer handle is closed in `finally`.
- Config: `usb.write_timeout` (seconds **per chunk**, default **10**, clamped 1–120; per printer
  like the rest of `usb:`). Status IOCTLs use 3 s (`IOCTL_TIMEOUT`).
- No retry: the rest of the job is never sent, the job is acked `failed` with that message, the
  printer goes `offline` until the next check (2 s), and the cashier reprints. Data cancelled
  once is never resent (a cut-off slip may have printed part).

### Paper / cover status (warning only)

`probe()` opens the device and asks `IOCTL_USBPRINT_GET_LPT_STATUS` (`0x220030`, one byte, LPT
bits `0x20` paper empty, `0x10` selected, `0x08` not-error). `0x20` → `"Paper out?"`; selected but
error bit clear → `"Printer reports an error (cover open?)"`; `0x00` (not implemented) or a
failing / hanging IOCTL → nothing. The printer **stays `online`** (cheap printers report these
bits wrong, and an offline printer fails jobs at once: § Offline printer); the write time limit
is the real guard. The agent sends it as heartbeat `meta.printer_warning` (new key, "" = none;
`printer_status` / `printer_error` unchanged) and `status.json` `printer_warning`. Other
transports have no `warning` (always "").

### Supervisor that can't get stuck (`app_support.AgentSupervisor`)

- Freeze (status not rewritten for 90 s): `kill()` → `wait(2 s)` (`KILL_WAIT_SECONDS`). Still
  alive → logged, kept in `zombies` (polled and reaped later), and the restart is scheduled
  anyway. `poll()` and `stop()` never raise (`stop`: terminate → wait → kill → 2 s → set aside).
- Markers, `<logs>/restarted-<printer id>.json` = `{reason, at, detail}`:
  `restarted_after_freeze` after a freeze kill; `crash` when a child exits by itself with a
  non-zero code (not when we stop / restart it; at most one per printer per 10 min, never over a
  marker still waiting).
- Each child start rotates `printer-<id>.log` over 5 MB to `.log.1` (one old file kept; a log
  still held by a set-aside process can't be renamed on Windows, tried again next start) and
  passes the log path in env `MEELMATE_PRINT_LOG_FILE` (or `--log-file`).

### Log upload (`logship.py`, `Agent.ship_logs`, `PrintApi.upload_log`)

- When: heartbeat response `send_log: true` → once, reason `requested` (a `true` within 60 s of
  our own upload is ignored: the server clears it on upload); at child start a restart marker for
  this printer → upload with its reason, then delete the marker. Marker first, then the ask.
- `POST print-jobs/agent/log/` `{agent_id, reason, text, agent_version}`, timeout (5, 15), on its
  own thread with its own request (the poll loop never waits for it).
- Text: a header line (version, printer, agent, computer, OS, reason, time), then
  `===== printer log: printer-<id>.log.1 + printer-<id>.log =====` and
  `===== app log: print-agent.log =====`, newest lines kept, whole lines only, **≤ 250 KB** in
  all (app log ≤ 64 KB / a quarter when the printer log is long). Secrets stripped first: the
  config token, `PrintAgent <x>`, `Authorization: …`, `token: …` / `"token": "…"` values.
- Failure (network, 4xx / 5xx / 429, anything): one log line, never raises, never touches
  printing; next try ≥ 60 s later (`LOG_RETRY_SECONDS`); a marker is given up (deleted) after
  3 failed tries (`MARKER_TRIES`); an ask keeps being retried while the server still sends it.
  No log file (agent run by hand) → no upload.

### Windows: no sleep

`win_support.keep_awake()` → `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` from
the app's main thread (lasts as long as that thread). No-op off Windows. Lid close / Start →
Sleep / power button still sleep; USB selective suspend is a power-plan setting, not changed.

### Tests

`tests/test_windows.py` (`UsbTimeLimitTests`: fake kernel32 whose write never completes → raises
within the limit, `CancelIoEx` called, written once; LPT bits; probe warning; `usb.write_timeout`;
`keep_awake`), `tests/test_logship.py` (supervisor kill that times out → new child, no exception,
marker; stop on a stuck child; crash marker; log rotation + env; log text tail / cap / secrets;
`send_log` → one upload; marker → upload + delete; failed uploads retry ≥ 60 s apart, give up
after 3, printing goes on; `printer_warning` in meta).
`tests/test_paper_low.py` (slip mm, DLE EOT bytes, USB / network status reads with time limits,
sensor errors never break printing, `paper_used_mm` on the ack, heartbeat `paper` → tray words +
amber, New roll call, check steps through the agent, capabilities from answers).

### Paper low + printer check (1.2.6, 2026-11-10)

Server side: print-jobs.md § Paper low + printer check (counter, PaperState, New roll, UI).

**Paper used per slip** (`render.doc_paper_mm` / `job_paper_mm`): the printed ack sends
`paper_used_mm` (`PrintApi.ack(..., paper_used_mm=)`, only when > 0; drawer kicks send none; an
older server ignores it). Measured from the rendered `Doc`, at 203 dpi (8 dots/mm):

| Op | Dots |
|---|---|
| normal line (`text` / `segs`) | current line spacing: 30 (ESC 2 default, 3.75 mm) or `ESC 3 n` = n |
| double-height line (`tall` / `big`) | 60 (2 default lines, 7.5 mm) |
| `feed` n (blank lines, the `CUT_FEED` before each cut) | n × spacing |
| "extra paper before the cut" | `feed_before_cut` × spacing per cut |
| native QR | (17 + 4 × version) × module, + one line; version = smallest that fits the data (byte mode, level M) |
| raster image | none printed today (a logo would add its height) |

`mm = round(dots × 25.4 / 203)`. Real GST bill on 58 mm ≈ 214 mm, KOT ≈ 41 mm. Copies are in the
Doc, so counted. Printer margins / line-spacing differences make it an estimate (±10 %).

**Paper sensor** (`printer_check.py`): `DLE EOT 4` (`10 04 04`), one answer byte; a real answer has
`byte & 0x93 == 0x12`. `0x60` bits → `out`, `0x0C` → `near_end`, else `ok`; nothing / not a status
byte → `no_answer`. Asked at every printer check while the printer is online (15 s) and after
each **printed** job only when the last ask was answered (a one-way printer costs nothing per job),
always **after** the ack. Wait 1 s (`SENSOR_TIMEOUT`); any error = `no_answer`; never fails or
delays a job, never makes the printer offline. Heartbeat `meta.paper_sensor`, `status.json`
`paper_sensor`. Warning text: `out` → "Paper out", `near_end` → "Paper low" in
`meta.printer_warning`; when the printer answers DLE EOT, its paper reading replaces the USB LPT
"Paper out?" (the LPT cover warning still shows).

Transports that can read (`query_status(command, timeout) -> bytes | None`):
- **Windows USB** (`win_usbprint_transport`): open → drain read (50 ms) → write → overlapped
  `ReadFile` (same `_overlapped` helper: timeout → `CancelIoEx`) → close.
- **WiFi / Ethernet** (`network_transport`): its own short TCP connection to :9100 (connect ≤ 3 s),
  send, `recv` within 1 s.
- Not (→ `no_answer`, counter only): Mac / Windows Bluetooth (opening the COM / RFCOMM link just to
  ask would slow every check), Mac USB (pyusb), Mac / Windows system printers, pretend printers.

**Heartbeat response `paper`** (PaperState | null) → `status.json` `paper` → Printers window card
(`paper_alert {level, text}`: "Paper low · about 4 bills left", "Paper low · change the roll soon",
"Paper out"; `printer_check.paper_text`) and the tray / menu bar (`menu_summary`: that printer's
dot and the icon turn amber, a top line "Counter printer: Paper low · about 4 bills left", the
printer's submenu shows it). A missing key (old server) leaves the last value.

**New roll fitted**: tray (Windows: Yes/No box; Mac: alert) and the card's link → `PrintersApi.new_roll(id)`
→ `app_support.new_roll` → `POST print-jobs/agent/new-roll/ {agent_id}` (the printer's own
agent_id, agent token). The agent has `PrintApi.new_roll` too. The next heartbeat (≤ 10 s) brings
the fresh `paper`.

**Printer check** (Printers window → **Check printer** on each card, and offered right after Add
printer). Steps run **inside the running agent, between jobs** (like the test page): the window
writes `<status>/<id>.check` = `{step, nonce}` (`PrintersApi.check_step`), the agent runs it in
`tick()` and writes `status.json` `check` = `{nonce, step, ok, error, at, sensors?}`; the window
polls `check_status(id, nonce)` (0.7 s, up to ~30 s; "starting" is retried for ~15 s). A paused
printer is refused ("Resume the printer first").
1. **Sensors** — DLE EOT 1 / 2 / 4, no paper; plain words ("paper OK, cover closed" / "does not
   answer status questions"); optional tick "has a paper-low sensor".
2. **Test slip** — `render.build_check_slip`: a 58 mm ruler (32 chars) and an 80 mm ruler (48
   chars), always a full cut → "Did the paper cut?" (Yes / No / No cutter), "Which ruler is the
   full paper width, on one line?" (58 / 80).
3. **Cash drawer** (optional) — pulse pins 2 and 5 → "Yes, it opened" / "No drawer".
4. **Beep test** (optional, 1.2.7) — `ESC B 3 2` → "Did it beep?" Yes / No / No buzzer →
   `capabilities.buzzer` yes / no / unknown.
5. **Connections** — this printer's connection + USB and WiFi search results (`discovery.py` via
   the helper) to tick the ones that are the same printer; Superadmin picks the WiFi backup route
   from these (§ 1.2.7 extras).

Every step has Skip (→ unknown). **Save check** → `PrintersApi.save_check` →
`printer_check.assemble_capabilities` → `<status>/<id>.capabilities.json` (no config change, no
restart); the agent re-reads it when it changes and sends heartbeat `meta.capabilities`
(print-jobs.md shape). `paper_sensor` there is upgraded to `near_end` once the agent has seen a
near-end answer. If the ruler answer differs from the printer's paper (and Superadmin did not set
it), or the answer is "No cutter", the printer's settings are updated too (that restarts it).

Known gap: the Mac Bluetooth `rfcomm` write (`writeSync`) has no time limit either; a stuck
channel freezes that child until the supervisor kills it (90 s; on macOS the kill works).

## 1.2.7 extras (agent 1.2.7, 2026-11-10)

Server side: print-jobs.md § Printer setup checklist + 1.2.7 extras. One build, `AGENT_VERSION =
"1.2.7"`, holding § Freeze-proof USB + log upload and § Paper low + printer check too. Every switch
comes from the heartbeat response; a missing key (older server) changes nothing, and the
defaults are: no backup route, no self-check, no buzzer, reprint on.

### 1. USB → WiFi backup route

- Heartbeat response `backup_route: {transport: "network", host, port} | null`. The agent makes a
  `NetworkTransport(host, port, timeout=3)` (3 s connect). A route equal to the main network route
  is ignored.
- Transports now say **nothing sent**: the exception carries `nothing_sent = True` (agent
  `nothing_sent(exc)`) when no byte reached the printer:
  - Windows USB: printer not found / can't open; the **first** 4 KB chunk failing at once, or timing
    out with `OVERLAPPED.InternalHigh == 0` after the cancel. A timeout whose cancel did not land
    (bytes unknown), or any failure after a chunk went through = **part sent**.
  - Network: connect failed (`sendall` failing after connect = part sent).
  - Any transport: `open()` failing (agent `_ensure_open`).
- `Agent._send`: main route; on a nothing-sent failure with a backup route → the same bytes on the
  backup; part sent → no retry anywhere (job fails as before, no double half bills). A job while
  the main printer is **offline** goes straight to the backup (instead of failing at once).
- Ack `printed` += `route: "main" | "backup"`. Heartbeat `meta.route_ok: {main: bool, backup:
  bool | null}` (backup reachability: a 3 s connect every 60 s, `BACKUP_CHECK_SECONDS`, and after
  each use). After a backup print the main printer stays `offline` until its next check.

### 2. Morning self-check

When the heartbeat says `self_check_enabled: true`: the first loop pass at or after **05:00 PC local
time** each day (the PC clock is taken as shop time; at app start if later). Runs the printer
check (probe + DLE EOT 4), DLE EOT 2 for the cover (or the LPT cover warning), and the backup
route connect; no paper. `meta.self_check = {at, ok, problems}` with plain words: "Printer not
found" / "Printer not reachable", "Paper out" / "Paper low", "Cover open", "WiFi backup not
reachable". Also on demand: check step `selfcheck` (setup checklist "Do it").
App: a failed self-check turns the printer amber in the tray / menu bar with a line "Counter
printer: Printer check: 1 problem · Paper low"; **Windows** also shows a notification once per
self-check (`WinApp.notify_self_checks`); the **Mac** app only shows the menu line (its alerts are
modal; no pop-up at 5 am).

### 3. KOT buzzer

`kot_buzzer: true` → `ESC B 3 2` (beep 3 × 100 ms) after every KOT / KOT_MOVE slip
(`render.decorate`, `Doc.beep`); no paper. Printer check step 4 "Beep test".

### 4. Shop logo on bills (`logo.py`)

BILL payload `logo: {url, width_px} | null`. `LogoCache.raster(logo, paper_mm)`:
- first sight of a URL starts a download on its own thread (requests, 10 s, ≤ 1 MB, http/https
  only) into `<support>/logo-cache/<sha1(url)>.img`; that bill prints **without** the logo; a
  failed URL is tried again after 10 min;
- cached → Pillow: flatten transparency on white, grey, scale to `width_px` (≤ 384 dots on 58 mm,
  576 on 80 mm), height ≤ 240 dots (30 mm), threshold at 50 % → 1-bit raster (1 = black);
- printed first on the bill, centred, `GS v 0` (`Doc.raster`), its height added to
  `paper_used_mm`. Any failure (no Pillow, bad image) → no logo, never a failed bill.
- Pillow: in `windows/requirements.txt` already (tray icon), so the Windows exe has it; added to
  `core/requirements.txt` for the Mac build (an old Mac build without it prints no logo).

### 5. Reprint last bill

Every printed BILL job is kept (`self.last_bill` + `<status>/<id>.lastbill.json`, loaded at
start). Tray (Windows / Mac printer submenu) and Printers window card **Reprint last bill** (shown
when `reprint_last_enabled` and a bill exists and the agent runs) → `PrintersApi.reprint_last` →
`<status>/<id>.reprint` → the agent prints it between jobs (like the test page) with a big
**REPRINT** line on top (and the logo), main route then backup by the same rule, then
`POST print-jobs/agent/reprint-event/ {agent_id, job_id}` (`PrintApi.reprint_event`; failure only
logged). Result in `status.json` `last_reprint`.

### 6. Setup checklist

Heartbeat response `setup` (Setup, print-jobs.md) → `status.json` `setup` → each Printers window
card: "✓ All set" or "Setup 6 of 9 · 2 to do" + Show → steps (Done / To do + hint / Not on this
printer). **Do it** on To do steps: `sensors` → check step 1, `paper_width` / `cutter` → step 2,
`drawer` → 3, `buzzer` → 4, `backup_route` → 5 (connections) + "ask MeelMate support to turn on
the WiFi backup route", `self_check` → runs the self-check now, `connected` → Connect; Superadmin-
only ones (`prints`, `paper_low`, `backup_printer`, `logo`, `log_upload`) say "Ask MeelMate support
to …".

### Tests

`tests/test_extras.py`: nothing-sent vs part-sent (USB not found, first-chunk 0-byte timeout,
second-chunk timeout, unknown transfer, network connect); backup only when nothing sent, offline
main → backup, backup down, `route` on the ack, `route_ok`, backup probe once a minute, backup =
main ignored; self-check after 05:00 once a day, problems words, off / older server; buzzer bytes +
step + capability; logo raster sizes, cache download once / retry after 10 min / bill without logo,
raster on top + mm; reprint with banner + event, survives restart, off, event failure; app cards,
tray self-check line + amber, reprint queue, beep / selfcheck steps; setup to status.
