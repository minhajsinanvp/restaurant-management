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

## Config (`print-agent/config.yaml`)

```yaml
api_base: https://api.meelmate.in/api/v1
tenant_slug: democafe
token: "<DRF token>"
agent_id: cafe-main          # unique per cafe PC (heartbeat / online)
device_label: foodchow-auto
poll_seconds: 2
heartbeat_seconds: 10
transport: auto              # auto | usb | bluetooth | network | dry-run
usb:
  vendor_id: 0x0456
  product_id: 0x0808
  libusb_path: ""            # macOS Homebrew path optional
bluetooth:
  port: /dev/cu.BlueToothPrinter
  baudrate: 9600
  address: ""                # blueutil MAC on macOS
  settle_seconds: 2.0
  drain_seconds: 1.0
  force_reconnect: true
network:
  host: ""                   # WiFi ESC/POS only (not Food Chow H58)
  port: 9100
```

**Device change later:** edit `config.yaml` only (USB ids / BT port / transport). Same agent binary.

## Distribution (Win / Mac / Linux)

Shareable **onedir** folders (PyInstaller `--noconsole`). Build on each OS:

| Script | Output |
|--------|--------|
| `build_macos.sh` | `dist/meelmate-print/` + cafe `.command` launchers |
| `build_linux.sh` | `dist/meelmate-print/` |
| `build_windows.ps1` | `dist\meelmate-print\` + cafe `.bat` launchers |

Cafe UX: **Test Print** → **Install & Start** (Mac LaunchAgent / Windows Task Scheduler — background + login auto-start). See [print-agent/CAFE_INSTALL.md](../../../print-agent/CAFE_INSTALL.md).

Zip the folder for cafes. Heartbeat: agent POSTs every `heartbeat_seconds`; Admin/API `GET .../print-jobs/agents/` → `is_online`.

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
cd print-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp config.example.yaml config.yaml   # edit token + slug
python -m meelmate_print
```

### CLI overrides

```bash
# Force Bluetooth test page (ignores yaml transport; works without config.yaml)
python -m meelmate_print --transport bluetooth --test-page

# Force USB / auto / dry-run
python -m meelmate_print --transport usb --test-page
python -m meelmate_print --transport bluetooth   # poll jobs over BT
```

`--test-page` prints local ESC/POS (no API). Label is `BT TEST OK` / `USB TEST OK` / `AUTO TEST OK` by transport.
If `config.yaml` is missing, Food Chow USB/BT defaults are used for test-page only.

## Client distribution (planned — no Python on cafe PC)

Cafe staff will not install Python. Keep `print-agent/` as source of truth; ship **binaries**:

| Phase | What | Why |
|---|---|---|
| **1 (next)** | PyInstaller (or Nuitka) one-file / one-folder builds: `meelmate-print-macos`, `meelmate-print-win.exe`, `meelmate-print-linux` | Fast; reuse current Python; CI build per OS |
| **1a (landed)** | macOS arm64 onedir: `print-agent/build_macos.sh` → `dist/meelmate-print/` | Cafe Mac USB; config.yaml beside binary |
| **1b** | Tiny first-run UI or `config.yaml` wizard + paste token (or deep-link from Admin) | Avoid CLI for owners |
| **2** | macOS `.pkg` / Windows InnoSetup / Linux `.deb` | Double-click install + optional autostart |
| **3 (optional)** | Rewrite agent in Go/Rust if PyInstaller size/AV false-positives hurt | Smaller native USB; only if needed |

**Not** browser print for kitchen/bill ESC/POS (no USB from web). Browser receipt stays preview/backup.

Bundled app needs: libusb (USB) on each OS; Windows may need Zadig/WinUSB once per printer; macOS may need notarization for Gatekeeper.

Lab keep: `python -m meelmate_print` for us. Production: download agent from Admin “Hardware” page.

## Out of this slice

- Named yaml profiles (`foodchow_h58`, `generic_escpos_80mm`)
- Multi-printer routing (KOT vs bill devices), auto-login token mint, reprint UI
- BLE-only printers without SPP `/dev/cu.*` (macOS)
- Windows RFCOMM / signed installers + CI release artifacts
