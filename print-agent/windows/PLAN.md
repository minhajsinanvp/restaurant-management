# MeelMate Print for Windows: development plan

Written 2026-10-25 on the Mac, to be built **on a Windows PC**. Work top to bottom. Each phase
ends with something you can test on real printers; tick the boxes as you go.

Project rules still apply: update `docs/v2/types/print-agent.md` before code, add a dated
`[DECISION]` / `[CODE_FACT]` / `[WORKAROUND]` note to `docs/v2/brain/LEARNING_LOG.md` after,
tick the gap in `docs/v2/brain/BRAIN.md` (Phase 3 #2 "Print anywhere").

Starting Claude Code on the Windows PC:

> Read `print-agent/windows/PLAN.md`, `docs/v2/types/print-agent.md` and
> `docs/v2/types/print-jobs.md`, then do the next unticked task.

## Order of work (updated 2026-10-25)

The user chose to **build every feature on the Mac first**, replace the current Mac app with it,
then build Windows on the same shared code. The Mac part is split into drops; each drop is
tested, pushed and merged to staging before the next.

| Step | What | Where | Status |
|---|---|---|---|
| **Mac drop 1** | Shared `core/` folder, `printers:` config, one agent child per printer (`Fleet`), old config moves by itself, pretend LAN printer for tests (= Phase 0 below) | Mac | ✅ 2026-10-25, agent 0.10.0 |
| **Mac drop 2** | Menu bar: one line per printer + worst-printer icon; **Printers window** (Connect · Printers cards · Add printer: find USB / Bluetooth / WiFi-Ethernet → test page → name → save · Replace printer · per-printer settings: paper, QR, cutter); "Prints:" shown **read-only** from the server (heartbeat sends the same text as Superadmin); warnings (2 catch-all printers, removing a printer that still prints something). Cash drawer is not an app setting: Superadmin's tick routes it | Mac | ✅ 2026-10-25, agent 0.11.0 |
| **Mac drop 3** | "Mac printer" connection (System Settings printers, raw, waits until really printed), `MeelMate-Print-1.0.0.dmg`, guides; the user's own Mac upgraded 0.7.0 → 1.0.0 (settings moved, same `agent_id`, test page printed on the Food Chow over Bluetooth). Still to test when a second printer is on the desk: separate bills / KOTs on two real printers, printer off, restart | Mac | ✅ 2026-10-25, agent 1.0.0 |
| **Web drop 4** | Superadmin → shop → Printers as cards grouped by computer (status, connection, paper, Prints chips you can change). Shop Admin → Printer stays as it is, plus the **Bill printing** choice moved there from Shop profile | Mac (web) | ✅ 2026-10-25 |
| **Windows** | Written on the Mac (2026-10-25, 1.1.0): Windows printer / USB (usbprint) / Bluetooth (COM) transports, tray (pystray) + Printers window (pywebview), Job Object, Run key, installer (Inno Setup); built and tested on Windows by GitHub Actions (`.github/workflows/print-app-windows.yml`). Next: install the Setup on the Windows PC and test with real printers (§6), fixes on the Mac | Mac + GitHub + Windows PC | testing |
| **Waiter app** | Print bill / pre-bill button; bills paid on the phone that never print when the shop prints "only when asked" (meelmate-app repo) | after the print apps | |

**Decided 2026-10-25:** what each printer prints is set **only in Superadmin → shop → Printers**.
The print app (Mac and Windows) shows it read-only and picks up changes by itself from the next
heartbeat, so shop staff can't change it by accident.

---

## 1. The short version

**What we build:** one app per shop computer, **MeelMate Print**, sitting in the Windows tray
(next to the clock). It drives **every printer the shop has**, whatever the connection:

| Connection | Typical printer | How the app reaches it |
|---|---|---|
| USB cable | counter bill printer | the Windows printer (driver), or straight to the USB port |
| Bluetooth | 58 mm portable printer | paired in Windows, found by its Bluetooth address |
| WiFi / LAN | kitchen printer on the shop network | IP address, port 9100 |

**Requirements (user, 2026-10-25), the same on Windows and Mac:**

- **Any connection:** USB, Bluetooth, WiFi, Ethernet (LAN). WiFi and Ethernet are the same to
  the app: an IP address and port 9100.
- **Any number of printers, mixed:** a shop may have one printer or several, on any mix of
  connections (e.g. Food Chow on USB + a Bluetooth printer + a LAN kitchen printer on one
  computer).
  - **0 printers** (just installed): the app stays connected and shows "No printer yet".
  - **1 printer:** prints everything; nothing to set in Superadmin (today's behaviour).
  - **2+ printers:** each shows in Superadmin → shop → Printers, which ticks what each prints.
- **Several computers in one shop:** each computer runs the app for the printers it can reach,
  and they all show in Superadmin.
- **Adding, removing or swapping a printer** happens in the app (find → test page → save). No
  file editing, no restart, and the other printers keep printing.

**Several printers:** inside the app each printer is its own printer to MeelMate.
Superadmin → shop → Printers already lists printers one by one and lets MeelMate tick what each
prints (Bills + cash drawer, KOT, KOT sections such as Bar) and its paper (58 / 80 mm).
So the **server needs no change** for multi-printer: the app reports 2, 3 or 4 printers
instead of 1.

**Build it on Windows? Yes.**

- PyInstaller only builds a Windows `.exe` on Windows.
- Everything new is Windows-only: Windows printers (spooler), the USB port, Bluetooth COM ports,
  the tray icon and the installer.
- Real printers must be plugged into the PC to test, and a tested Windows app is the pilot's
  handover blocker (the pilot counter PC is Windows).

The shared part (bill / KOT layout, talking to the server, the multi-printer config) is plain
Python and is tested on both machines.

**Is the Mac app fine?** For one printer, yes. For several printers, or a USB printer other
than the Food Chow lab model, no. Keep it (don't rewrite) and give it the same multi-printer
pieces first (Mac drops 2–3, see "Order of work"). Details in §7.

---

## 2. What already exists (reuse, don't rebuild)

All in `print-agent/core/meelmate_print/` (moved from `macos/` in 0.10.0).

| Module | Does | Windows plan |
|---|---|---|
| `render.py` | bill / KOT / table move / credit note / Z report / drawer kick → ESC/POS bytes, 58 + 80 mm | reuse as is |
| `agent.py` | poll → print → ack → heartbeat loop for **one** printer; printer check; paper from Superadmin | reuse as is (one loop per printer) |
| `api.py` | server calls, `Authorization: PrintAgent <token>` | reuse as is |
| `config.py` | yaml → `AgentConfig` (one printer) | add the `printers:` list (§3.4) |
| `network_transport.py` | WiFi / LAN raw TCP 9100 | reuse as is |
| `usb_transport.py` | pyusb + libusb | Mac only. On Windows it needs Zadig, which removes the printer's driver, so it is replaced (§3.2) |
| `bluetooth_transport.py`, `rfcomm_transport.py` | Mac Bluetooth | Mac only |
| `mac_support.py` | `AgentSupervisor` (child process, restart with backoff, kill when status goes stale), connect check, config helpers | move the cross-platform parts to `app_support.py` |
| `mac_app.py` | menu-bar UI | Mac only |
| `preview.py`, tests, `tests/fixtures/*.json` | preview without a printer; 160+ stdlib tests on real payloads | must also pass on Windows |
| `windows/cafe/*.bat`, `windows/build.ps1` | old command-line build (copies the Mac source) | replaced by the installer in Phase 3 |

Server (live, nothing to change for Phases 0–2):

- One `PrintAgent` row per `agent_id`, and that row is what Superadmin shows as a printer.
- Each poll **claims** the jobs it returns, so two printers never print the same job.
- The printer map (`print-jobs.md` § Printer map) ticks what each printer prints. A new printer
  in a managed shop starts as `prints_nothing`.
- Paper per printer, and copies per kind.
- The heartbeat response returns `routing` (`stations` / `all` / `none`), `stations`,
  `prints_nothing`, `paper_mm` and `shop`.

---

## 3. Target design

### 3.1 One app, many printers

```
MeelMatePrint.exe  (tray icon + setup window; never touches a printer itself)
│
├─ child  --run --printer counter   agent_id "counter-pc"          USB (Windows printer "XP-80C")  → Bills + drawer
├─ child  --run --printer kitchen   agent_id "counter-pc-kitchen"  WiFi 192.168.1.60:9100           → KOT
└─ child  --run --printer bar       agent_id "counter-pc-bar"      Bluetooth 66:32:D8:85:FB:52      → KOT: Bar
          │
          each child = today's agent loop: poll (own agent_id) → print → ack → heartbeat
```

The app runs each printer in its own child process, as the Mac app does today. A stuck printer
(a Bluetooth open hanging for 20 s, a frozen USB port) blocks and restarts only itself, and the
other printers keep printing. `AgentSupervisor` already restarts children and kills them when
they go stale.

Rules:

- The **first printer keeps the PC's existing `agent_id`**, so routing already set in
  Superadmin stays. Extra printers get `<pc-id>-<printer-id>` (slug, ≤ 64 chars).
- `device_label` = the name typed in the app ("Kitchen printer").
- The same physical printer can't be added twice. Dedupe by connection key: Windows printer
  name / USB VID:PID + serial / Bluetooth address / host:port.
- **Two catch-all printers race.** With 2+ printers and no printer map, every printer reports
  `routing: "all"` and whichever polls first takes the job, so a bill can come out in the kitchen.
  When 2+ printers report `all`, the app shows *"Ask MeelMate to set what each printer prints"*
  (Superadmin → shop → Printers). A printer with `prints_nothing` shows *"Waiting for MeelMate to
  choose what this printer prints"*.

### 3.2 Connections on Windows

| Config `transport` | How | Use when | Watch out |
|---|---|---|---|
| `windows`: Windows printer (spooler, RAW) | pywin32: `OpenPrinter` → `StartDocPrinter` (datatype `RAW`) → `StartPagePrinter` → `WritePrinter` → `EndPagePrinter` → `EndDocPrinter`. ESC/POS bytes pass through the driver untouched. | **Default for USB.** Any printer listed in Settings → Printers, with the vendor driver or the built-in **Generic / Text Only** driver on port `USB001`. Also covers Bluetooth / LAN printers that a vendor installed as Windows printers. | **(1)** The spooler accepts the bytes even when the printer is off. **Never ack `printed` just because `WritePrinter` worked.** Watch the job (`GetJob` / `EnumJobs`) until it leaves the queue. On error, offline, paper out or a 20 s timeout, delete it (`SetJob` … `JOB_CONTROL_DELETE`) and ack `failed`: a KOT that prints late, or twice after Retry, is worse than a fail. **(2)** v4 (XPS) drivers silently drop `RAW` (0-byte job), so detect them (`PRINTER_DRIVER_XPS` flag, or `Get-PrinterDriver` MajorVersion 4) and use datatype `XPS_PASS`. **(3)** A paused printer or one set to "Use printer offline" → probe says offline. |
| `usb` (Windows): direct USB, nothing to install | ctypes + SetupAPI: list `GUID_DEVINTERFACE_USBPRINT` `{28d78fad-5a12-11d1-ae5b-0000f803a8c2}` device paths (`\\?\usb#vid_0456&pid_0808#…`), then `CreateFile` → `WriteFile`. Windows' own `usbprint.sys` serves every USB printer-class device. | Plug and play when no Windows printer is set up. Setup can show "USB printer 0456:0808" as soon as it's plugged in. | **Spike it first (Phase 1).** It should work but isn't proven on our printers yet. The open may fail while a spooler job holds the port. |
| `libusb` (today's `usb`) | pyusb + WinUSB installed with Zadig | last resort only | Zadig swaps the driver, so the printer disappears from Windows printers. Not for cafés. |
| `bluetooth` (Windows) | Pair in Settings → Bluetooth (PIN usually `0000` or `1234`). Windows makes an **outgoing COM port** ("Standard Serial over Bluetooth link"). Config stores the printer's **address**; at each open the app finds its COM port with pyserial `list_ports` (the hardware id contains the address; skip incoming ports, which show `000000000000`). Write in chunks with `write_timeout`, flush, close. Option `method: socket` uses Python's RFCOMM socket `(address, channel 1)` and needs no COM port at all. | any classic (SPP) Bluetooth printer | COM numbers change after re-pairing, which is why the config stores the address. Opening the COM port of a sleeping printer blocks 10–20 s, which is fine in its own child. Printer name comes from the registry `HKLM\SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices\<addr>\Name`. **BLE-only** printers (the "print from the phone app" minis) get no COM port, so they wait for Phase 5. |
| `network` | today's raw TCP 9100 | WiFi / LAN printers | The printer's IP must not change: set a DHCP reservation in the router, or a static IP with the vendor tool. Printer and PC must be on the same network. Setup scans the PC's own network for port 9100. |

**Printer check** (heartbeat `printer_status`, every 30 s):

| Kind | Online means |
|---|---|
| `windows` | the printer exists and is not paused, offline or in error |
| `usb` | the device path is present |
| `bluetooth` | paired, and its COM port is present. Don't open the port every 30 s: it wakes the printer and drains its battery. |
| `network` | a TCP connect succeeds |

### 3.3 "All printers": printer languages and quirks

The connection is half of it; the other half is which bytes the printer understands.

| Printer type | Covered by | When |
|---|---|---|
| ESC/POS: Epson TM, TVS RP, Xprinter, HOIN / Food Chow, Rongta, Gainscha, Everycom, Posiflex, most Bixolon / Citizen. Practically every Indian café thermal printer. | today's `render.py` | now |
| ESC/POS printers whose QR / cut / feed behave differently | per-printer options below | Phase 1 |
| Image (raster) mode: send the whole slip as a picture (`GS v 0`) | universal fallback for odd clones, **and how Malayalam will print** | Phase 5 |
| Star (Star Line / StarPRNT) | most Star models have an ESC/POS emulation switch, so use that; native mode later | Phase 5 |
| Printers with only a Windows driver and no raw language (e.g. Star TSP100 futurePRNT) | "Windows driver (GDI)" mode: draw the slip as an image and print it through the driver | Phase 5 |

Per-printer options (the defaults suit most printers):

- `paper` 58 / 80 (Superadmin wins, exists), `cols` override (exists, e.g. 42 on some 80 mm),
  `print_qr` (exists), `cash_drawer` (exists), `kot_layout` (exists).
- **New** `cut: full | partial | none` (today always full `GS V 0`) and `feed_before_cut`
  (some printers cut through the last line). Defaults must produce exactly today's bytes.
- **New** `bluetooth.chunk_bytes` + `chunk_delay_ms` (cheap Bluetooth printers drop data on long
  bills).

### 3.4 Config file: the `printers:` list

```yaml
# %LOCALAPPDATA%\MeelMate Print\config.yaml  (written by the app; holds the shop token)
api_base: https://api.meelmate.in/api/v1
token: "<shop print token>"
pc_id: counter-pc              # was agent_id
poll_seconds: 2
heartbeat_seconds: 10

printers:
  - id: counter                # local id (slug)
    name: Counter printer
    agent_id: counter-pc       # first printer keeps the old agent_id
    transport: windows
    windows: {printer: "XP-80C"}
    paper: 80
    cash_drawer: true
  - id: kitchen
    name: Kitchen printer
    agent_id: counter-pc-kitchen
    transport: network
    network: {host: 192.168.1.60, port: 9100}
    cash_drawer: false
    kot_layout: {default: {big_items: true}}
  - id: bar
    name: Bar printer
    agent_id: counter-pc-bar
    transport: bluetooth
    bluetooth: {address: "66:32:D8:85:FB:52"}
    cash_drawer: false
    enabled: true              # false = paused, not deleted
```

- `load_config(path, printer_id)` merges the top-level shared keys with that printer's keys and
  returns the **same one-printer `AgentConfig` as today**, so `agent.py` doesn't change.
- A file **without `printers:`** is today's single-printer file and becomes one printer `main`
  with the top-level keys. Old Mac configs, the CLI and the Windows `.bat`s keep working.
- Unknown keys survive a write (`read_raw` / `write_raw` already keep them).

### 3.5 Where things live on Windows

| What | Where |
|---|---|
| App | `%LOCALAPPDATA%\Programs\MeelMate Print\MeelMatePrint.exe` (per-user install, no admin) |
| Config | `%LOCALAPPDATA%\MeelMate Print\config.yaml` (only that Windows user can read it) |
| Status per printer | `%LOCALAPPDATA%\MeelMate Print\status\<printer-id>.json` |
| Logs | `%LOCALAPPDATA%\MeelMate Print\logs\app.log` + `<printer-id>.log`, rotated. **ASCII lines only**: a cp1252 console once choked on `→` (LEARNING_LOG 2026-10-24). |
| Start with Windows | `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` → `MeelMate Print` (replaces the Task Scheduler `.bat`) |
| One copy only | named mutex `Local\MeelMatePrint` |

### 3.6 Repo layout: one shared core

Done in 0.10.0 (Mac drop 1); `windows/build.ps1` no longer copies anything. Target layout:

```
print-agent/
  core/                         ← shared (moved from macos/)
    meelmate_print/
      render.py agent.py api.py config.py preview.py __main__.py
      network_transport.py usb_transport.py bluetooth_transport.py rfcomm_transport.py
      win_spooler_transport.py win_usbprint_transport.py win_bluetooth_transport.py   ← new
      discovery.py              ← new: find printers (USB / Bluetooth / WiFi scan / Windows printers)
      app_support.py            ← new: supervisor + fleet + connect check (from mac_support)
      mac_app.py mac_support.py ← Mac only, imported only on darwin
      win_app.py                ← new, Windows only: tray + setup window
      ui/setup.html setup.js    ← new: setup window, later shared with the Mac app
    tests/  (+ fixtures)
    requirements.txt            ← platform markers: pyobjc on darwin; pywin32, pystray, Pillow on win32
  macos/    build.sh, spec
  windows/  build.ps1, installer.iss, PLAN.md
```

---

## 4. Phases

### Phase 0: shared core + multi-printer config ✅ (Mac drop 1, 2026-10-25, agent 0.10.0)

- [x] `print-agent/core/` holds `meelmate_print/`, `tests/`, `requirements.txt`,
      `config.example.yaml`, `run_agent.py`; `macos/build.sh` and `windows/build.ps1` build
      from it (no more copying).
- [x] `config.py`: `printers:` list, `load_config(path, printer_id=None)`, single-printer
      back-compat (printer `main`), `agent_id` rule, dedupe, `with_printers_list` (migration),
      `add_printer` / `update_printer` / `remove_printer`, `printer_signature`.
- [x] `__main__.py`: `--printer <id>` (run / test page / probe / once), `--list-printers`,
      `--virtual-printer [HOST:]PORT` + `--virtual-out DIR` (pretend LAN printer).
- [x] `app_support.py`: `AgentSupervisor` (moved from `mac_support`, re-exported there) + `Fleet`.
- [x] Tests: 29 new in `tests/test_printers.py` (217 total). Verified against the local API with
      three pretend printers: food KOT → kitchen, drink KOT → bar, bill + drawer → counter.
- [x] Contract: `docs/v2/types/print-agent.md` § Several printers.
- [x] Mac drop 2: `discovery.py` (USB / Bluetooth / WiFi-Ethernet scan, `--discover`).
- [ ] `--print-file payload.json --printer <id>` (print a fixture through the real transport):
      first Windows task with the hardware matrix (§6).
- [ ] Windows: run the core tests on Windows and fix any `/tmp`, `chmod` or path-separator
      assumption (first task on the Windows PC).
- Note for Windows: the Mac children exit when the app dies because they watch `getppid()`.
  That doesn't work on Windows (a dead parent's pid stays), so use the Job Object (Phase 2).

### Already built on the Mac for Windows (reuse, don't rebuild)

Mac drops 1–3 made most of the Windows app shared code in `print-agent/core/meelmate_print/`:

| Piece | File | Windows work left |
|---|---|---|
| Several printers, one agent child each | `config.py`, `app_support.Fleet` | children in a Job Object; `CREATE_NO_WINDOW` |
| Printers window (connect, cards, Add printer, replace, settings, pause, remove) | `ui/printers.html` + `app_api.PrintersApi` | show it with pywebview: `webview.create_window(..., js_api=Bridge)` where `Bridge.call(method, params)` returns `PrintersApi.call(...)`; the page already talks to `window.pywebview.api.call` |
| Tray text (one line per printer, worst-printer tone, warning) | `app_api.menu_summary(state)` | pystray menu from it |
| "Windows printer" tab | page tab `system` (labelled "Windows printer" when `platform == "windows"`), `discovery.list_system_printers()` | return spooler printers there (`EnumPrinters`) with `choice: {transport: windows, windows: {printer}}` |
| Test page on a running printer | `status/<id>.test` request file (agent) | nothing |
| WiFi / Ethernet search, pretend printers | `discovery.scan_network`, `--virtual-printer` | nothing |
| "Prints" read-only from the server | heartbeat `prints` / `prints_from_agent_row` | nothing |

### Phase 1: Windows connections, command line only (3–4 days + printer time)

Set up the PC first (§5).

- [ ] `win_spooler_transport.py` (`transport: windows`): RAW write, wait for the job to leave
      the queue, delete + fail on error / timeout, `XPS_PASS` for v4 drivers, probe.
- [ ] **Spike**, then `win_usbprint_transport.py` (`transport: usb` on Windows): SetupAPI listing
      + `CreateFile` / `WriteFile` via ctypes; VID:PID + serial from the device path. If the spike
      fails on our printers, drop it and rely on Windows printers.
- [ ] `win_bluetooth_transport.py` (`transport: bluetooth` on Windows): address → COM port
      lookup, pyserial write in chunks with `write_timeout`, probe without opening the port;
      `method: socket` RFCOMM option.
- [ ] `render.py`: `cut` and `feed_before_cut` options. Defaults = today's bytes (tests prove it).
- [ ] `discovery.py`, Windows part: Windows printers (`EnumPrinters`: name, port, driver), USB
      printer devices, paired Bluetooth printers with their COM port.
- [ ] Unit tests with fake Win32 / serial objects for each transport (no hardware in unit tests).
- [ ] Fill the hardware matrix (§6) for every printer on the desk.

**Done when:** on the Windows PC, `MeelMatePrint.exe --run` with a three-printer config (USB +
Bluetooth + WiFi) prints a real staging order's bill on the counter printer and its KOT on the
kitchen printer. Pulling the USB cable must make that job **Not printed** in the POS, never a
fake **Printed ✓**.

### Phase 2: tray app + setup window (4–5 days)

- [ ] `win_app.py` tray icon (pystray + Pillow): green = every printer online, amber = one or
      more offline, red = not connected to MeelMate. Menu items:
  - the shop name
  - one line per printer: its status and what it prints
  - Printers & setup…
  - Test page ▸
  - Open log
  - Start with Windows ✓
  - Quit
- [ ] Setup window: **pywebview** (WebView2 on Windows, WKWebView on Mac) showing local HTML from
      `ui/`. JS talks to Python through pywebview's `js_api`: no local web server, no open port.
      Pages:
  1. **Connect**: paste the print token. The connect check heartbeats, which proves the token
     and shows "Connected to <shop>".
  2. **Printers**: one card each, with name, connection, online / offline, paper, and what it
     prints from the heartbeat ("Bills + drawer", "KOT", "Waiting for MeelMate to choose").
     Buttons: Test page / Rename / Settings / Remove.
  3. **Add printer**: tabs USB · Bluetooth · WiFi / LAN · Windows printer. Each tab lists what
     discovery found, plus "Type IP". Pick one → test page → "Did it print?" Yes → name it → save.
- [ ] Windows notification when a printer goes offline or a job fails (at most one per printer
      per 5 min).
- [ ] Children start with `CREATE_NO_WINDOW` and sit in a Windows **Job Object**
      (kill-on-close), so quitting the tray never leaves orphan printer processes.
- [ ] Banner when 2+ printers report `routing: all` (§3.1).

**Done when:** a non-technical person starting from a fresh Windows user can connect the shop
and add a USB, a WiFi and a Bluetooth printer without touching a file.

### Phase 3: installer, start with Windows, signing (2–3 days)

- [ ] PyInstaller **onedir**, windowed (`--noconsole`): one exe serves as tray, printer children
      and CLI (`MeelMatePrint.exe --run --printer x`). Onedir starts faster than onefile, and
      Defender flags it less often.
- [ ] Inno Setup 6 `installer.iss`:
  - per-user install (`PrivilegesRequired=lowest`), Start-menu shortcut, Run key
  - closes the running app before an upgrade; keeps the config on upgrade
  - output `MeelMate-Print-Setup-1.0.0.exe`
  - if the WebView2 runtime is missing, runs Microsoft's Evergreen bootstrapper
- [ ] Optional `config.yaml` next to the installer is imported on first run (one-shop installer).
      Never ship a generic installer with a token inside.
- [ ] Migration: remove the old Task Scheduler job `MeelMatePrint` and import its `config.yaml`.
- [ ] Signing: an unsigned exe shows SmartScreen "Windows protected your PC" (More info → Run
      anyway). Before a wide rollout, get a code-signing certificate (or a cloud signing service
      that accepts Indian companies) and sign the exe + installer with `signtool`. If Defender
      flags the exe, submit it to Microsoft's security intelligence portal.
- [ ] Update notice: the heartbeat response adds `latest_version` + `download_url` (small server
      change), and the tray shows "Update available". Automatic download comes later.

**Done when:** after installing on a clean Windows 10 and a clean Windows 11 PC and rebooting,
the printers print without anyone opening anything.

### Phase 4: the Mac app gets the same

Moved first: Mac drops 2 and 3 (see "Order of work" at the top and §7).

### Phase 5: later

- Raster printing (whole slip as image): **Malayalam KOTs** (the pilot kitchen reads Malayalam)
  and odd clones.
- BLE-only Bluetooth printers (`bleak`, Windows + Mac).
- "Windows driver (GDI)" mode for printers with no ESC/POS.
- Paper-out / cover-open check before printing (`DLE EOT 4` read-back over USB direct, network
  and Bluetooth).
- Remote setup: the app reports discovered printers in heartbeat `meta`; Superadmin adds or
  renames printers from the office.
- Re-find a WiFi printer whose IP changed, by its MAC address (`arp -a`).
- Star native mode.

---

## 5. Windows PC setup (once)

1. Windows 10 or 11, 64-bit.
2. Install Git, **Python 3.12 or 3.13 64-bit** from python.org (tick "Add python.exe to PATH"),
   Claude Code, and (for Phase 3) Inno Setup 6.
3. Get the code and this plan (HTTPS, or add the PC's SSH key to GitLab):

```powershell
git clone https://gitlab.com/minhajsinan/meelmate.git
```

```powershell
cd meelmate; git checkout v2/foundation
```

4. Python environment (the shared code is in `print-agent\core`):

```powershell
cd print-agent\core; py -3.12 -m venv .venv
```

```powershell
.\.venv\Scripts\pip install -r requirements.txt pyinstaller
```

```powershell
.\.venv\Scripts\python -m unittest discover -s tests -v
```

5. Use a **staging** shop's print token (Superadmin → shop → Printer) with the staging API in
   `api_base`. Never put a production token on a dev PC.
6. Power settings, on this PC **and every café PC**:
   - never sleep while plugged in
   - Device Manager → USB Root Hub and the Bluetooth adapter → Power Management → untick
     "Allow the computer to turn off this device"
   - power plan → USB selective suspend: Disabled

---

## 6. Hardware test matrix

On the desk:

- the Food Chow / HOIN 58 mm (lab; Bluetooth + USB)
- one common 80 mm USB printer (TVS RP3160 / Xprinter XP-80 / Epson TM-T82)
- one LAN or WiFi 80 mm printer
- **the pilot shop's exact model**

Print each fixture with `MeelMatePrint.exe --print-file tests\fixtures\<file>.json --printer <id>`.

| Printer | Connection | Test page | Bill GST | KOT | Table move | Z report | Drawer | UPI QR | Off → Not printed | On → next prints | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Food Chow 58 | USB (Windows printer) | | | | | | | | | | |
| Food Chow 58 | USB direct | | | | | | | | | | |
| Food Chow 58 | Bluetooth | | | | | | | | | | |
| 80 mm USB | USB (Windows printer) | | | | | | | | | | |
| 80 mm LAN | WiFi / LAN | | | | | | | | | | |
| Pilot model | ? | | | | | | | | | | |

Multi-printer scenarios (with a staging shop and real POS orders):

- [ ] Three printers with the printer map set: bill → counter only, KOT → kitchen, bar items → bar.
- [ ] Kitchen printer off: the KOT shows **Not printed** + Retry in the POS. Turn it on and press
      Retry: it prints **once**.
- [ ] Restart the PC: every printer comes back without clicking anything.
- [ ] Two printers, no printer map: the app shows the warning.
- [ ] Bluetooth printer asleep for 30 min: the next KOT still prints (maybe a few seconds later).
- [ ] Router restart: the WiFi printer keeps its IP and prints.

---

## 7. The Mac app: what to change

**Today (0.9.0) it's good for:**

- one printer per Mac
- Bluetooth (rfcomm, reliable)
- WiFi by a typed IP
- USB, but only the Food Chow lab model (USB ids fixed at `0456:0808` unless someone edits the
  file)

**Not suitable for:**

- several printers: one config, one agent, one "Printer ▸" choice
- other USB printers
- finding WiFi printers on the network

**Changes** (after Windows Phase 2, so both apps share one setup window):

| # | Change | Why |
|---|---|---|
| 1 | One agent child per printer (`Fleet` from Phase 0); menu-bar icon = worst printer status | several printers |
| 2 | Menu: one line per printer (status + what it prints), Add printer…, per-printer Test page / Remove | several printers |
| 3 | Setup window = the same HTML as Windows, through pywebview (WKWebView) | one UI to maintain |
| 4 | USB: list connected USB printers (pyusb `find_all`, printer interface class 7) and save their VID:PID | any USB printer, not only Food Chow |
| 5 | WiFi: scan for port 9100 (shared `discovery.py`) | no typing IPs |
| 6 | Optional `transport: cups`: a Mac printer queue, `lp -d <queue> -o raw` | printers that only work through a Mac driver |
| 7 | Migrate the config on first launch: single → `printers:`, keeping the `agent_id` | Superadmin routing doesn't reset |

The Bluetooth code stays as it is: each Bluetooth printer is its own child with its own rfcomm
channel. **Verdict: keep the Mac app, extend it; don't rewrite it.**

---

## 8. Risks and things to confirm

| Risk | Plan |
|---|---|
| The pilot PC runs Windows 7 / 8 | Python 3.12+ needs Windows 10+. Ask the shop now. |
| The spooler says "done" but nothing printed | watch the job status; fail + delete on timeout (§3.2) |
| Defender / SmartScreen blocks an unsigned exe | onedir build; code signing in Phase 3 |
| Two catch-all printers race for jobs | app warning + printer map (§3.1) |
| Bluetooth COM port number changes | store the address, look the port up at every open |
| WiFi printer IP changes | DHCP reservation in the café checklist; later re-find by MAC |
| PC sleeps / USB power saving | power settings (§5.6) on every café PC |
| The shop token sits on the PC | config in that Windows user's own AppData; rotate it from Superadmin if the PC is lost |

Ask the pilot shop before Phase 3:

- [ ] Windows version (Settings → System → About), 64-bit?
- [ ] Printer brand / model, connection (USB / Bluetooth / WiFi), paper 58 or 80?
- [ ] A separate kitchen printer? A cash drawer on the bill printer?
- [ ] Does the counter PC stay on all day? Who logs in to Windows?

---

## 9. Done for the pilot handover

- [ ] Installer on the pilot PC; printers added through the app (no file editing).
- [ ] Bill, KOT, drawer and Z report print on the real printers. A printer that's off shows
      **Not printed**, and the PC recovers after a restart.
- [ ] `docs/v2/types/print-agent.md` § Windows app, a LEARNING_LOG entry, and BRAIN.md Phase 3
      #2 ticked.
