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

1. Unzip **MeelMate-Print-Mac.zip**. Drag **MeelMate Print** into **Applications**.
2. Plug the printer **USB**. Power ON. Paper correct side.
3. First time: right-click **MeelMate Print** → **Open** (Gatekeeper).
4. Click **Test Print**. Paper should show **USB TEST OK**.
5. Click **Start**. Printing stays on after restart. No Terminal window.
6. Use POS → send kitchen → KOT should print.

To stop later: open the app again → **Stop**.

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

1. Mac: edit `print-agent/macos/config.yaml` then `./build_macos.sh` → send `dist/MeelMate-Print-Mac.zip`
2. Windows: `.\build_windows.ps1`, edit `dist/meelmate-print/config.yaml`, zip the whole folder

Do not ask cafe staff to run `curl` or edit YAML in the happy path.
