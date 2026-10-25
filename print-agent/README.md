# MeelMate print agent

| Folder | Use |
|--------|-----|
| [`core/`](core/) | Shared agent code (`meelmate_print/`), tests, `requirements.txt`, `config.example.yaml`. Mac and Windows build from here (0.10.0) |
| [`macos/`](macos/) | Café Mac — **MeelMate Print.app** (menu bar): `./build.sh` → DMG |
| [`windows/`](windows/) | Next (Windows PCs) — plan: [`windows/PLAN.md`](windows/PLAN.md) |

## Several printers on one computer (0.10.0)

One app drives every printer of the computer, any mix of USB / Bluetooth / WiFi / Ethernet.
`config.yaml` keeps the connection at the top and one entry per printer under `printers:`;
each printer is its own print app to MeelMate (own `agent_id`), so Superadmin → shop →
Printers lists it and ticks what it prints. The app runs one agent child per printer. An
old one-printer config moves to `printers:` by itself on the first launch of 0.10.0 and keeps
its `agent_id` (Superadmin keeps its ticks). Contract: `docs/v2/types/print-agent.md`
§ Several printers.

```bash
cd print-agent/core
python3 -m meelmate_print --list-printers -c config.yaml           # the printers, as JSON
python3 -m meelmate_print --run --printer kitchen -c config.yaml    # one printer's agent
python3 -m meelmate_print --virtual-printer 9101 --virtual-out /tmp/vp   # pretend LAN printer
```

## Mac app (0.6.0)

```bash
cd print-agent/macos
./build.sh                  # → dist/MeelMate-Print-0.6.0.dmg (+ .zip), generic: no token inside
./build.sh --bake-config    # one shop only: bakes ./config.yaml (with its token) into the app
```

Café install:

1. Pair the printer in System Settings → Bluetooth (PIN usually **1234**).
2. Open the DMG → drag **MeelMate Print** to Applications → open it (first time:
   right-click → Open; it is ad-hoc signed, not notarised).
3. **Connect to MeelMate**: paste the shop print token (Superadmin → Printer). The app
   heartbeats at once, so Admin → Printer and the POS pill show it live.
4. **Choose your printer** (paired Bluetooth printers are listed) → allow Bluetooth → test page.

It then runs from the menu bar (printer icon, top right: green = printer online, amber =
printer offline, red = not connected) and starts at login. The POS shows `Printer online`
and each KOT as `Sent → Printing → Printed ✓` (or `Not printed` + Retry). Config lives in
`~/Library/Application Support/MeelMate Print/`, log in `~/Library/Logs/MeelMate/`.
Installing 0.6.0 replaces the old AppleScript app's background agent (same login item).

Dev run without building: `python -m meelmate_print --app` (set `MEELMATE_PRINT_HOME=/tmp/x`
to keep config, status and log away from the real install). Bluetooth needs the *process*
that runs it to have Bluetooth permission: the built app asks once; Terminal works; the
Claude Code shell does not (macOS aborts it).

## What it prints (agent 0.5.0)

Job kinds `bill` (GST Tax Invoice / Bill of Supply / Pre-bill, Rule 46 layout),
`credit_note`, `z_report`, `kot` (new / ADD-ON / CANCEL, with a station header such as
`BAR`) and `drawer_kick` (cash drawer pulse, no paper). 58 mm = 32 columns,
80 mm = 48 columns. Modifiers (0.5.0) print as `  + Extra cheese` under the item on
KOTs, and with their price on bills / credit notes. Table moves (0.5.0): `kot_move`
slips (`** TABLE MOVE **`, `T3 -> T5`, the moved items, "Deliver to T5 - do not cook
again"); only agents that ask for `kot_move` get them. Kitchen notes (0.5.0) print whole
(up to 80 chars, wrapped) as `  > Less spicy, No onion - for kid` on KOTs and move slips. UPI QR on open bills via the printer's native QR command
(`print_qr: false` to turn off). Layout: `core/meelmate_print/render.py`;
contract: `docs/v2/types/print-agent.md`, `receipt.md`, `print-jobs.md`.

Paper (0.8.0): superadmin chooses 58 / 80 mm per printer (Superadmin → shop → Printers). It
comes with the heartbeat and wins over `paper:` in config.yaml from the next job (an explicit
`cols:` still wins for columns; null = config). The log says `paper -> 80mm (from Superadmin)`;
status.json, the Mac test page and `--preview --status-file <status.json>` use it too.

## Kitchen / bar printers (0.4.0)

One agent per printer. In `config.yaml`:

```yaml
stations: [bar]     # codes from Admin -> Printer -> Stations ([] = everything else)
cash_drawer: false  # true only on the printer the cash drawer is plugged into
kot_layout:
  default: {big_items: false, copies: 1}
  bar: {show_seat: false}
```

A single-printer cafe changes nothing: an agent without stations still prints every job.
Stations can also be assigned per agent in Admin -> Printer (that wins over the file).

## Preview without a printer

```bash
cd print-agent/core
python3 -m meelmate_print.preview tests/fixtures/bill_gst.json --width 58
python3 -m meelmate_print.preview tests/fixtures/z_report.json --width 80
python3 -m meelmate_print.preview tests/fixtures/kot_bar.json --width 58 --config config.example.yaml
python3 -m meelmate_print.preview tests/fixtures/drawer_no_sale.json
python3 -m meelmate_print.preview tests/fixtures/kot_move.json --width 58
# built app: dist/meelmate-print/meelmate-print --preview payload.json --width 58
```

## Tests

```bash
cd print-agent/core
python3 -m unittest discover -s tests -v    # stdlib only, no printer/API
```

## Build notes

- `./build.sh` needs `.venv-brew` (or `.venv`, Python ≥ 3.10) with `../core/requirements.txt` +
  pyinstaller, and Homebrew `libusb`. It runs the tests first, then builds a windowed
  PyInstaller app, adds `LSUIElement` + `NSBluetoothAlwaysUsageDescription` to Info.plist,
  re-signs ad-hoc and makes the DMG.
- Signing is ad-hoc (`codesign -s -`). Notarisation needs an Apple developer account
  (café: right-click → Open the first time).
- Bump `AGENT_VERSION` in `meelmate_print/config.py` only; `build.sh` reads it.
- The old `--transport usb` AppleScript launcher (`MeelMatePrint.applescript`) is no longer
  built; the CLI (`python -m meelmate_print`, `run_agent.py`) is unchanged for Terminal and Windows.
