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
| `PrintJob` payload (bill/kot JSON) | yes | no |
| ESC/POS layout (`render.py`) | yes for 58mm ESC/POS | 80mm width / Star/ZPL later |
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

## Config (`print-agent/macos/config.yaml`)

```yaml
api_base: https://api.meelmate.in/api/v1
tenant_slug: democafe
token: "<shop print_agent_token>"   # NOT staff DRF Token — from Admin → Printer
agent_id: cafe-main          # unique per cafe PC (heartbeat / online)
device_label: foodchow-auto
poll_seconds: 2
heartbeat_seconds: 10
transport: usb
usb:
  vendor_id: 0x0456
  product_id: 0x0808
```

Agent sends `Authorization: PrintAgent <token>`. Shop token survives staff password changes; rotate only from Admin → Printer (or `POST .../agent/token/rotate/`).

**Device change later:** edit `config.yaml` only. Same agent binary.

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

- Named yaml profiles (`foodchow_h58`, `generic_escpos_80mm`)
- Multi-printer routing (KOT vs bill devices), reprint UI
- BLE-only printers without SPP `/dev/cu.*` (macOS)
- Windows RFCOMM / signed installers + CI release artifacts
