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
| `PrintJob` payload (bill / kot / credit_note / z_report JSON) | yes | no |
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

## Rendering (agent 0.3.0)

`meelmate_print/render.py` builds a small op list (`Doc`) per job, then writes it as ESC/POS
bytes (`to_escpos`) or a plain-text preview (`to_text`). It prints **only server values**
(never computes tax).

| Job kind | Layout |
|---|---|
| `bill` | Rule 46 bill from `receipt.md`: DUPLICATE / VOID banner, supplier (trade + legal name, address, state + code, phone, GSTIN), title (TAX INVOICE / BILL OF SUPPLY / PRE-BILL), number (never `OPEN-…`), date, table/order, place of supply, buyer (B2B), lines (SAC once if uniform, else per line + GST %), subtotal, discount + reason, "Service charge (voluntary)", taxable value, per-rate CGST/SGST or IGST table, total GST, round off, GRAND TOTAL (bold, double height), amount in words, payments, balance due, UPI QR (open bills), composition legend, "Reverse charge: No", FSSAI, footer |
| `credit_note` | DUPLICATE, supplier, CREDIT NOTE, CN no / date, against invoice + date, buyer, reason, refund method, lines (taxable), tax reversal table, CREDIT TOTAL, issued / approved by, signature |
| `z_report` | Z REPORT #n (X when not closed), business date, opened/closed, sales, GST by rate, payments, refunds, voids, cash drawer (expected / counted / variance / denominations), pay-in/out, open bills, force-close, signature |
| `kot` | ADD-ON / CANCEL KOT banner, `Kot No <order>-<seq>` + time, tall table, items + qty (cancel = `-qty`), seat, kitchen note, reason |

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
cd print-agent/macos
python -m meelmate_print --preview tests/fixtures/bill_gst.json --width 58
python -m meelmate_print.preview payload.json --width 80 --escpos out.bin   # raw bytes too
```

Accepts a full PrintJob, an API envelope (`{"data": …}`) or a bare payload (kind guessed,
or `--kind bill|kot|credit_note|z_report`). Works in the built binary too.

### Tests

```bash
cd print-agent/macos && python3 -m unittest discover -s tests -v
```

Fixtures in `tests/fixtures/` are real democafe payloads (GST, IGST override, composition,
duplicate, pre-bill with UPI, credit note, Z report, KOT new/add-on/cancel). Stdlib only.

## Config (`print-agent/macos/config.yaml`)

```yaml
api_base: https://api.meelmate.in/api/v1
token: "<shop print_agent_token>"   # from Superadmin → Printer — identifies the shop
tenant_slug: ""                     # optional (token is enough)
agent_id: cafe-main
device_label: foodchow-auto
paper: 58          # 58 (32 cols) | 80 (48 cols, Font A); optional cols: 42
print_qr: true     # native ESC/POS QR for UPI on open bills
…
```

Agent sends `Authorization: PrintAgent <token>`. `X-Tenant-Slug` is optional. Rotate only from Superadmin → Printer.

## Distribution

| Folder | Status |
|--------|--------|
| `print-agent/macos/` | Active — `./build.sh` → `MeelMate-Print-Mac.zip` |
| `print-agent/windows/` | Later — build on Windows when needed |

Cafe UX: Mac **MeelMate Print.app**. Build: `print-agent/macos/build.sh`.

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
cd print-agent/macos
source .venv-brew/bin/activate   # or create venv — see README.md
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

Lab: `cd print-agent/macos && python -m meelmate_print`. Production: cafe `.app` / zip.

## Out of this slice

- Malayalam / non-Latin text as raster (`GS v 0`) images
- Category → station routing (one KOT per station) + fallback printer
- Cash drawer kick (`ESC p`) on cash payment
- CANCEL KOT for partial void (fired line qty reduced)
- Printing X reports / Z reprints from the agent (only day close enqueues a Z job)

- Named yaml profiles (`foodchow_h58`, `generic_escpos_80mm`)
- Multi-printer routing (KOT vs bill devices), reprint UI
- BLE-only printers without SPP `/dev/cu.*` (macOS)
- Windows RFCOMM / signed installers + CI release artifacts
