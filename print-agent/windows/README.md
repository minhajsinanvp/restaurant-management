# MeelMate Print — Windows

**Not active yet.** Use this folder when you start the Windows cafe build.

**Plan (2026-10-25): [PLAN.md](PLAN.md)**: tray app, every printer of the shop (USB / Bluetooth /
WiFi) from one app, installer. The steps below are the old command-line build it replaces.

## Setup when ready (on a Windows PC)

1. Copy agent source from Mac folder (keep in sync):

```powershell
# From repo root, on Windows (or after cloning):
Copy-Item -Recurse ..\macos\meelmate_print .\meelmate_print
Copy-Item ..\macos\run_agent.py .\run_agent.py
```

2. Create venv and build:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt pyinstaller
.\build.ps1
```

3. Edit `dist\meelmate-print\config.yaml` (token) → zip the folder for cafes.

## Already here

| Path | Role |
|------|------|
| `cafe\*.bat` | Test Print / Install & Start / Stop / Uninstall |
| `config.example.yaml` | Template |
| `requirements.txt` | Same deps as Mac + `tzdata` (Windows has no IANA zones) |
| `build.ps1` | PyInstaller onedir (run after copying source) |

Paper width / QR: set `paper: 58|80` and `print_qr` in `config.yaml` (see macOS README).
From 0.8.0 a paper chosen in Superadmin → shop → Printers wins over `paper:` (an explicit `cols:`
still wins for columns); it arrives with the heartbeat, no restart. `Test Print.bat` has no status
file, so its test page uses `paper:` from config.yaml (or add `--width 80`).
Stations / cash drawer (0.4.0): `stations: [kitchen]`, `cash_drawer: true|false`, `kot_layout`
— same keys as the macOS config (see `config.example.yaml`). Drawer kicks are raw ESC/POS
bytes, so they work over USB (WinUSB) and network the same way.
Modifiers + table moves (0.5.0): nothing to configure — copy the current `macos/meelmate_print`
source (version comes from `meelmate_print/config.py`, `AGENT_VERSION`). Shops with modifier groups
need an agent built from 0.5.0+ source; table move slips (`kot_move`) only reach 0.5.0+ agents.
Preview without a printer: `meelmate-print.exe --preview payload.json --width 80`.

Do not build Windows from this Mac — build on Windows.
