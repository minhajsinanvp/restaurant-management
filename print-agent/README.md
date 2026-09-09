# MeelMate print agent (USB ESC/POS)

Runs on the **cafe Mac/PC** next to the printer. Polls MeelMate API `PrintJob` queue and prints bills / KOTs.

POS never talks to USB. Swap printer later = change USB ids in config.

## Setup (macOS + Food Chow USB)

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
3. Printer: USB plugged, power ON, paper correct direction, lid closed.

### Get a token quickly

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/auth/login/ \
  -H 'Content-Type: application/json' \
  -H 'X-Tenant-Slug: democafe' \
  -d '{"email":"owner@democafe.test","password":"pass12345"}'
```

Use `data.token` in `config.yaml`.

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
python -m meelmate_print --test-page
python -m meelmate_print

# Binary
./dist/meelmate-print/meelmate-print --test-page
./dist/meelmate-print/meelmate-print
```

## End-to-end test

1. Start API (`docker compose up -d`) + agent (`python -m meelmate_print`).
2. POS: open ticket → send kitchen → should print **KOT**.
3. Pay + close bill → should print **BILL**.
4. Agent logs `ack printed`.

## New printer later

Edit `usb.vendor_id` / `usb.product_id` (and libusb path if needed). ESC/POS layout stays.
Bluetooth: `transport: auto|bluetooth`, `bluetooth.port`, optional `bluetooth.address` for `blueutil`.

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| USB not found | Unplug/replug; power on; check ids with earlier detect script |
| Blank paper | Paper reverse — flip roll (see printer manual) |
| BT `wrote` + ACK but blank | Agent held dead cu port — restart agent (now reopens per job); `blueutil --connect <addr>` |
| Auth error | Fresh token; `X-Tenant-Slug` matches |
| macOS libusb | Homebrew `libusb`; path in config |

Types: `docs/v2/types/print-agent.md`, `docs/v2/types/print-jobs.md`.
