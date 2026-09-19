# MeelMate Print Agent — share with cafe users

One **universal** agent. Build once per OS into a **folder** you zip and copy.
Cafe staff double-click **Test Print** then **Install & Start** (background + auto-start on login).

See **[CAFE_INSTALL.md](CAFE_INSTALL.md)** for the cafe-facing guide.

## Architecture

```
POS → MeelMate API (server) → PrintJob queue
              ↑ poll + heartbeat + ack
     meelmate-print/  (cafe Win|Mac folder, background)
              ↓ USB
         thermal printer
```

Server knows the agent is **live** when heartbeats arrive (`last_seen` within ~45s).

## Folder you share (after build)

```
meelmate-print/
  meelmate-print[.exe]
  _internal/
  config.yaml                    # PRE-FILL before shipping
  Test Print.command|.bat
  Install & Start.command|.bat   # LaunchAgent / Task Scheduler
  Stop.command|.bat
  Uninstall.command|.bat
  START.txt
  CAFE_INSTALL.md
```

Zip the whole folder. Do **not** ship only the `.exe` without `_internal`.

## Build (developers)

| OS | Script | Output |
|----|--------|--------|
| macOS arm64 | `./build_macos.sh` | `dist/meelmate-print/` |
| Linux | `./build_linux.sh` | `dist/meelmate-print/` |
| Windows | `.\build_windows.ps1` | `dist\meelmate-print\` |

```bash
# Mac example
./build_macos.sh
# edit dist/meelmate-print/config.yaml (token)
# zip dist/meelmate-print → MeelMate-Print-Mac.zip
```

Each OS must be built **on that OS**. Binaries use `--noconsole` (no black window when backgrounded).

## Cafe flow (happy path)

1. Unzip to fixed path (`Applications/MeelMate Print` or `C:\MeelMate\Print`)
2. USB plug printer
3. **Test Print** → ink on paper
4. **Install & Start** once → background + reboot auto-start
5. POS send kitchen / close bill

## Background + auto-start

| OS | Mechanism |
|----|-----------|
| Mac | LaunchAgent `~/Library/LaunchAgents/com.meelmate.print.plist` (`RunAtLoad` + `KeepAlive`) |
| Windows | Task Scheduler `MeelMatePrint` (At log on) |

**Do not move the folder** after Install — paths are baked into the LaunchAgent / task.

## Device config may change

| Change | Edit in `config.yaml` (MeelMate or trained staff) |
|--------|--------------------------------------------------|
| New USB printer | `usb.vendor_id` / `product_id` |
| Different API / shop | `api_base`, `tenant_slug`, `token` |
| Second counter PC | new `agent_id` |

POS / server code stays the same.

## Do not

- Run the agent on the cloud server for USB printers
- Commit real `config.yaml` tokens
- Delete `_internal` from the share folder
- Ask cafe staff to leave a Terminal window open (Install & Start handles background)
