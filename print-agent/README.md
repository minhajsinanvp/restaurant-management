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

## What it prints (agent 0.3.0)

Job kinds `bill` (GST Tax Invoice / Bill of Supply / Pre-bill, Rule 46 layout),
`credit_note`, `z_report` and `kot` (new / ADD-ON / CANCEL). 58 mm = 32 columns,
80 mm = 48 columns. UPI QR on open bills via the printer's native QR command
(`print_qr: false` to turn off). Layout: `macos/meelmate_print/render.py`;
contract: `docs/v2/types/print-agent.md`, `receipt.md`, `print-jobs.md`.

## Preview without a printer

```bash
cd print-agent/macos
python3 -m meelmate_print.preview tests/fixtures/bill_gst.json --width 58
python3 -m meelmate_print.preview tests/fixtures/z_report.json --width 80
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
