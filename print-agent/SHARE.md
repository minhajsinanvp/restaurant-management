# MeelMate Print Agent — share with cafe users

One **universal** agent. Build once per OS into a **folder** you zip and copy.
Cafe Macs get **MeelMate Print.app** (double-click, dialogs only). Config lives in `print-agent/macos/config.yaml` before pack. Windows still uses folder + `.bat`.

See **[CAFE_INSTALL.md](CAFE_INSTALL.md)** and **[macos/README.md](macos/README.md)**.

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

**Mac (send this):** `dist/MeelMate-Print-Mac.zip` → **MeelMate Print.app**  
Fill `print-agent/macos/config.yaml` before `./build_macos.sh` / `macos/pack_app.sh`. App contains only `meelmate-print` + `_internal` + `config.yaml`.

**Windows:** zip the whole `meelmate-print/` folder (include `_internal`). Do **not** ship only the `.exe`.

## Build (developers)

| OS | Script | Output |
|----|--------|--------|
| macOS arm64 | `./build_macos.sh` | `dist/MeelMate-Print-Mac.zip` (`.app`) |
| Linux | `./build_linux.sh` | `dist/meelmate-print/` |
| Windows | `.\build_windows.ps1` | `dist\meelmate-print\` |

```bash
# Mac example
# edit macos/config.yaml (token)
./build_macos.sh
# → dist/MeelMate-Print-Mac.zip
```

Each OS must be built **on that OS**. Binaries use `--noconsole` (no black window when backgrounded).

## Cafe flow (happy path)

1. Mac: drag **MeelMate Print.app** to Applications. Windows: unzip to `C:\MeelMate\Print`
2. USB plug printer
3. **Test Print** → ink on paper
4. **Start** (Mac app) or **Install & Start** (Windows) → background + reboot auto-start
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
