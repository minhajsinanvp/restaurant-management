# MeelMate print agent (ESC/POS)

Runs on the **cafe Mac/PC/Linux** next to the printer. Polls MeelMate API `PrintJob` queue, prints bills/KOTs, and **heartbeats** so the server knows it is online.

POS never talks to USB or Bluetooth. Swap printer later = change `config.yaml` — not a POS rewrite.

**Share with cafes:** see [CAFE_INSTALL.md](CAFE_INSTALL.md) (staff) and [SHARE.md](SHARE.md) (build/zip).

Cafe staff: **Test Print** → **Install & Start** (background + auto-start after reboot). Launchers live in `cafe/` and are copied into the build folder.

## Setup (dev)

```bash
cd print-agent
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp config.example.yaml config.yaml
```

1. Login to POS/Admin (or API) and copy your **DRF Token**.
2. Edit `config.yaml`:
   - `tenant_slug`: e.g. `democafe`
   - `token`: paste token
   - `api_base`: `http://127.0.0.1:8000/api/v1` (Docker API)
3. Printer: power ON, paper correct direction (thermal side), lid closed.

### Get a token quickly

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/auth/login/ \
  -H 'Content-Type: application/json' \
  -H 'X-Tenant-Slug: democafe' \
  -d '{"email":"owner@democafe.test","password":"pass12345"}'
```

Use `data.token` in `config.yaml`.

## USB

Plug cable; set `transport: usb` (or `auto`). Lab ids: vendor `0x0456` product `0x0808`.

## Bluetooth (Food Chow SPP — jubail-style)

Jubail Linux: `rfcomm bind` → `open('/dev/rfcomm0','wb')` → write ESC/POS.  
MeelMate macOS: same raw write to `/dev/cu.BlueToothPrinter` (no pyserial).

1. **Unplug USB** — `auto` prefers USB when the cable is present.
2. Pair in macOS Bluetooth; PIN **1234**.
3. Confirm: `ls /dev/cu.*` → often `/dev/cu.BlueToothPrinter`.
4. Put MAC in `bluetooth.address` (`blueutil --paired`) so each job reconnects.
5. Stop the agent before re-pairing in System Settings.

```bash
python -m meelmate_print --transport bluetooth --test-page
```

## WiFi (Food Chow LAN — jubail `:9100`)

```yaml
transport: network
network:
  host: 192.168.x.x   # printer IP
  port: 9100
```

```bash
python -m meelmate_print --transport network --test-page
```

## macOS binary (no Python on cafe Mac)

```bash
# one-time on build Mac (Homebrew Python — not pyenv)
/opt/homebrew/bin/python3 -m venv .venv-brew
.venv-brew/bin/pip install -r requirements.txt pyinstaller
brew install libusb   # if needed
./build_macos.sh
```

Output: `dist/meelmate-print/` (folder — keep together). Edit `config.yaml` next to binary → `./meelmate-print`.

arm64 only for now. Windows/Linux binaries later. Server deploy plan: `docs/v2/deploy/TEST_DROPLET.md`.

## Commands

```bash
# Dev (Python)
python -m meelmate_print --transport bluetooth --test-page
python -m meelmate_print --transport usb --test-page
python -m meelmate_print --transport bluetooth   # poll jobs over BT
python -m meelmate_print                         # uses config.yaml transport

# Binary
./dist/meelmate-print/meelmate-print --transport bluetooth --test-page
./dist/meelmate-print/meelmate-print
```

`--transport` overrides `config.yaml`. `--test-page` works without `config.yaml` (Food Chow defaults).

## End-to-end test

1. Start API (`docker compose up -d`) + agent (`python -m meelmate_print --transport bluetooth` if no USB).
2. POS: open ticket → send kitchen → should print **KOT**.
3. Pay + close bill → should print **BILL**.
4. Agent logs `ack printed`.

## New printer later

Edit `usb.vendor_id` / `usb.product_id` (and libusb path if needed). ESC/POS layout stays.
Bluetooth: `transport: auto|bluetooth`, `bluetooth.port`, optional `bluetooth.address` for `blueutil`.
Future: named yaml `profile` (e.g. `foodchow_h58` → `generic_escpos_80mm`) — cols, cut bytes, USB/BT defaults.

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| USB not found | Unplug/replug; power on; check ids |
| Blank paper | Paper reverse — flip roll (see printer manual) |
| BT `wrote` + ACK but blank | Agent held dead cu port — restart agent (reopens per job); `blueutil --connect <addr>` |
| `auto` always USB | Unplug cable, or force `--transport bluetooth` |
| Port missing | Pair again; PIN 1234; `ls /dev/cu.*` |
| Auth error | Fresh token; `X-Tenant-Slug` matches |
| macOS libusb | Homebrew `libusb`; path in config |

Types: `docs/v2/types/print-agent.md`, `docs/v2/types/print-jobs.md`.
