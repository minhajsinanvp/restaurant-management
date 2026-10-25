# MeelMate Print — Windows

The Windows app (1.1.0): a **tray icon** next to the clock and the same **Printers window** as
the Mac app, driving every printer of the PC (USB, Bluetooth, WiFi / Ethernet, Windows printers).
Contract: `docs/v2/types/print-agent.md` § Windows app. Plan and status: [PLAN.md](PLAN.md).

## Get the installer (no Windows build machine needed)

Every push to `v2/foundation` that touches `print-agent/` builds it on GitHub
(`.github/workflows/print-app-windows.yml`): tests on Windows, PyInstaller, Inno Setup.

1. github.com → the project → **Actions** → **Windows print app** → the latest green run.
2. **Artifacts** → `MeelMate-Print-Windows` → unzip → `MeelMate-Print-Setup-<version>.exe`.

## Install on the shop PC (Windows 10 / 11, 64-bit)

1. Bluetooth printer? Pair it first: Settings → Bluetooth & devices (PIN 0000 or 1234).
   A printer that only works with its Windows driver: add it in Settings → Printers & scanners.
2. Run `MeelMate-Print-Setup-<version>.exe` (no admin needed). It is not signed yet: on
   "Windows protected your PC" click **More info → Run anyway**.
3. The **Printers** window opens on **Connect**: paste the shop print token (Superadmin → shop →
   Printer) → Connect. The app now starts with Windows.
4. **Add printer**: USB / Bluetooth / WiFi-Ethernet / Windows printer → test page → name → save.
5. MeelMate support ticks what each printer prints in Superadmin → shop → Printers.

Tray icon: green = all printers online, amber = a printer is off, red = not connected. Right-click
for the printers, test pages, pause, Printers…, Start with Windows, Open log folder, Quit.
Closing the window keeps the app printing in the tray. Settings and logs:
`%LOCALAPPDATA%\MeelMate Print\` (`config.yaml`, `status\`, `logs\`).

Upgrade: run the newer Setup (it closes the running app first). Uninstall: Settings → Apps →
MeelMate Print (settings stay).

## Build on a Windows PC (optional)

```powershell
cd print-agent\windows
.\build.ps1        # Python 3.12 64-bit + Inno Setup 6 → dist\MeelMate-Print-Setup-<version>.exe
```
