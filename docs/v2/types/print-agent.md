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

New printer brand = new **profile** (USB ids, cut command), not a POS rewrite.

## Lab profile (Food Chow / HOIN HOP-H58)

```
usb_vendor_id:  0x0456
usb_product_id: 0x0808
paper: 58mm (print width ~48mm / 384 dots)
protocol: ESC/POS
```

## Config (`print-agent/config.yaml`)

```yaml
api_base: http://127.0.0.1:8000/api/v1
tenant_slug: democafe
token: "<DRF token>"
poll_seconds: 2
device_label: foodchow-auto
transport: auto          # auto = USB if plugged else Bluetooth
usb:
  vendor_id: 0x0456
  product_id: 0x0808
  libusb_path: /opt/homebrew/lib/libusb-1.0.dylib   # macOS Homebrew
bluetooth:
  port: /dev/cu.BlueToothPrinter   # ls /dev/cu.* after pair
  baudrate: 9600
  address: "66:32:E6:DF:1F:FF"     # optional; blueutil --connect each job
  settle_seconds: 1.5
```

**macOS BT caveat:** long-held `/dev/cu.*` can `write()` OK while paper stays blank.
Agent re-opens serial (and optional `blueutil --connect`) **per job**. Never leave agent holding port during Settings pair/reconnect.


## Run

```bash
cd print-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp config.example.yaml config.yaml   # edit token + slug
python -m meelmate_print
```

## Client distribution (planned — no Python on cafe PC)

Cafe staff will not install Python. Keep `print-agent/` as source of truth; ship **binaries**:

| Phase | What | Why |
|-------|------|-----|
| **1 (next)** | PyInstaller (or Nuitka) one-file / one-folder builds: `meelmate-print-macos`, `meelmate-print-win.exe`, `meelmate-print-linux` | Fast; reuse current Python; CI build per OS |
| **1a (landed)** | macOS arm64 onedir: `print-agent/build_macos.sh` → `dist/meelmate-print/` | Cafe Mac USB; config.yaml beside binary |
| **1b** | Tiny first-run UI or `config.yaml` wizard + paste token (or deep-link from Admin) | Avoid CLI for owners |
| **2** | macOS `.pkg` / Windows InnoSetup / Linux `.deb` | Double-click install + optional autostart |
| **3 (optional)** | Rewrite agent in Go/Rust if PyInstaller size/AV false-positives hurt | Smaller native USB; only if needed |

**Not** browser print for kitchen/bill ESC/POS (no USB from web). Browser receipt stays preview/backup.

Bundled app needs: libusb (USB) on each OS; Windows may need Zadig/WinUSB once per printer; macOS may need notarization for Gatekeeper.

Lab keep: `python -m meelmate_print` for us. Production: download agent from Admin “Hardware” page.

## Out of this slice

- Multi-printer routing (KOT vs bill devices), auto-login token mint, reprint UI
- BLE-only printers without SPP `/dev/cu.*` (macOS)
- Signed installers + CI release artifacts (phase 1–2 above)
