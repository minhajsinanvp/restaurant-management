# MeelMate print agent

| Folder | Use |
|--------|-----|
| [`macos/`](macos/) | Cafe Mac — edit `config.yaml`, run `./build.sh` |
| [`windows/`](windows/) | Later (Windows PCs) — copies the source from `macos/` |

```bash
cd print-agent/macos
# edit config.yaml (api_base, token, paper: 58|80)
./build.sh
# → dist/MeelMate-Print-Mac.zip
```

Cafe: unzip → Applications → right-click Open → Test Print → Start.

## What it prints (agent 0.5.0)

Job kinds `bill` (GST Tax Invoice / Bill of Supply / Pre-bill, Rule 46 layout),
`credit_note`, `z_report`, `kot` (new / ADD-ON / CANCEL, with a station header such as
`BAR`) and `drawer_kick` (cash drawer pulse, no paper). 58 mm = 32 columns,
80 mm = 48 columns. Modifiers (0.5.0) print as `  + Extra cheese` under the item on
KOTs, and with their price on bills / credit notes. Table moves (0.5.0): `kot_move`
slips (`** TABLE MOVE **`, `T3 -> T5`, the moved items, "Deliver to T5 - do not cook
again"); only agents that ask for `kot_move` get them. Kitchen notes (0.5.0) print whole
(up to 80 chars, wrapped) as `  > Less spicy, No onion - for kid` on KOTs and move slips. UPI QR on open bills via the printer's native QR command
(`print_qr: false` to turn off). Layout: `macos/meelmate_print/render.py`;
contract: `docs/v2/types/print-agent.md`, `receipt.md`, `print-jobs.md`.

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
cd print-agent/macos
python3 -m meelmate_print.preview tests/fixtures/bill_gst.json --width 58
python3 -m meelmate_print.preview tests/fixtures/z_report.json --width 80
python3 -m meelmate_print.preview tests/fixtures/kot_bar.json --width 58 --config config.example.yaml
python3 -m meelmate_print.preview tests/fixtures/drawer_no_sale.json
python3 -m meelmate_print.preview tests/fixtures/kot_move.json --width 58
# built app: dist/meelmate-print/meelmate-print --preview payload.json --width 58
```

## Tests

```bash
cd print-agent/macos
python3 -m unittest discover -s tests -v    # stdlib only, no printer/API
```

## Build notes

- `./build.sh` needs `.venv-brew` (or `.venv`) with `requirements.txt` + pyinstaller,
  Homebrew `libusb`, and a filled `config.yaml` (it is copied into the app — the zip
  carries the shop token, so send it only to that shop).
- Signing is ad-hoc (`codesign -s -`); no Apple developer identity needed. Notarisation
  is still a follow-up (cafe right-click → Open the first time).
- Bump `AGENT_VERSION` in `meelmate_print/config.py` and the two `PlistBuddy` lines in
  `build.sh` together.
