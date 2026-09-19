# MeelMate Print Agent — share with cafe users

One **universal** Python agent. Build once per OS into a **folder** you zip and copy.
Users edit only `config.yaml` when the printer / API / token changes.

## Architecture

```
POS → MeelMate API (server) → PrintJob queue
              ↑ poll + heartbeat + ack
     meelmate-print/  (cafe Win|Mac|Linux folder)
              ↓ USB / BT / network
         thermal printer
```

Server knows the agent is **live** when heartbeats arrive (`last_seen` within ~45s).
API: `POST /api/v1/print-jobs/agent/heartbeat/` · `GET /api/v1/print-jobs/agents/`

## Folder you share (after build)

```
meelmate-print-macos/          # or -windows / -linux
  meelmate-print               # or meelmate-print.exe
  _internal/ …                 # PyInstaller deps (keep together)
  config.example.yaml
  config.yaml                  # USER EDITS THIS
  START.txt
```

Zip the whole folder. Do **not** ship only the `.exe` without `_internal`.

## Build (developers)

| OS | Script | Output |
|----|--------|--------|
| macOS arm64 | `./build_macos.sh` | `dist/meelmate-print/` |
| Linux | `./build_linux.sh` | `dist/meelmate-print/` |
| Windows | `.\build_windows.ps1` | `dist\meelmate-print\` |

Then rename/copy for share:

```bash
# example after mac build
cp -R dist/meelmate-print dist/meelmate-print-macos
# zip dist/meelmate-print-macos for users
```

Each OS must be built **on that OS** (or CI runner). Cross-compile is not supported for PyInstaller USB stacks.

## Cafe setup (users)

1. Unzip folder somewhere permanent (e.g. `C:\MeelMate\` or `/Applications/MeelMate/`).
2. Copy `config.example.yaml` → `config.yaml` if needed.
3. Set `api_base`, `tenant_slug`, `token`, `agent_id` (unique per PC).
4. Plug USB Food Chow (preferred). For a different printer later, change `usb.vendor_id` / `product_id` or `transport` — **no new app download**.
5. Test: `./meelmate-print --test-page` (Windows: `meelmate-print.exe --test-page`).
6. Run: `./meelmate-print` and leave it open (or install as login/service — later).

### Get token

```bash
curl -s -X POST https://api.meelmate.in/api/v1/auth/login/ \
  -H 'Content-Type: application/json' \
  -H 'X-Tenant-Slug: YOUR_SLUG' \
  -d '{"email":"owner@…","password":"…"}'
```

Use `data.token` in `config.yaml`.

## Device config may change

| Change | Edit in `config.yaml` |
|--------|------------------------|
| New USB printer | `usb.vendor_id` / `product_id` |
| Switch to Bluetooth | `transport: bluetooth` + `bluetooth.port` |
| WiFi ESC/POS LAN | `transport: network` + `network.host` |
| Different API | `api_base` + `token` |
| Second counter PC | new `agent_id` (e.g. `cafe-counter-2`) |

POS / server code stays the same.

## Background later

- macOS: LaunchAgent plist pointing at binary
- Windows: Task Scheduler at logon or tray wrapper
- Linux: systemd user service

Same binary; only how it starts differs.

## Do not

- Run the agent on the cloud server for USB printers
- Commit real `config.yaml` tokens
- Delete `_internal` from the share folder
