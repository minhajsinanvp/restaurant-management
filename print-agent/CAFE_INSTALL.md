# MeelMate Print — Cafe install (Mac & Windows)

For counter staff with little technical knowledge.  
MeelMate prepares the zip with `config.yaml` already filled (API + token).

## What you get

| Double-click | What it does |
|--------------|--------------|
| **Test Print** | Prints a sample slip (checks USB printer). No internet needed. |
| **Install & Start** | Runs in the **background** and **auto-starts after reboot**. |
| **Stop** | Stops the agent (no more auto-print until Install again). |
| **Uninstall** | Removes auto-start. Safe to delete the folder after. |

## Mac

1. Unzip to **`Applications/MeelMate Print/`** (keep this path forever).
2. Plug Food Chow **USB** (Bluetooth not used in cafe setup).
3. First time: right-click **Test Print.command** → **Open** (Gatekeeper).
4. Confirm paper shows **USB TEST OK**.
5. Open **Install & Start.command** once.
6. Restart the Mac once to confirm it comes back by itself.
7. Use POS → send kitchen → KOT should print.

Logs (if support asks): `~/Library/Logs/MeelMate/print-agent.log`

## Windows

1. Unzip to **`C:\MeelMate\Print\`** (keep this path forever).
2. Plug Food Chow **USB**.
3. Double-click **Test Print.bat** → check paper.
4. Double-click **Install & Start.bat** once  
   (if Windows asks, allow Task Scheduler / Run).
5. Restart the PC once to confirm auto-start.
6. Use POS → send kitchen → KOT should print.

Rare: if USB not found, MeelMate may install Zadig WinUSB once.

## Offline vs online

| Check | Needs internet? | How |
|-------|-----------------|-----|
| Printer hardware | No | **Test Print** |
| Full MeelMate print | Yes | Agent running + POS kitchen/bill |

If the internet is down, POS can still take orders offline; thermal print resumes when the agent can reach the server again.

## MeelMate (before handing zip)

1. Build on that OS: `./build_macos.sh` or `.\build_windows.ps1`
2. Edit `dist/meelmate-print/config.yaml`: `api_base`, `tenant_slug`, `token`, `agent_id`, `transport: usb`
3. Zip the **whole** `meelmate-print` folder (include `_internal`)
4. Name zip `MeelMate-Print-Mac.zip` or `MeelMate-Print-Windows.zip`

Do not ask cafe staff to run `curl` or edit YAML in the happy path.
