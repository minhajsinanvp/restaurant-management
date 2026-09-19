# MeelMate Print — Windows

**Not active yet.** Use this folder when you start the Windows cafe build.

## Setup when ready (on a Windows PC)

1. Copy agent source from Mac folder (keep in sync):

```powershell
# From repo root, on Windows (or after cloning):
Copy-Item -Recurse ..\macos\meelmate_print .\meelmate_print
Copy-Item ..\macos\run_agent.py .\run_agent.py
```

2. Create venv and build:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt pyinstaller
.\build.ps1
```

3. Edit `dist\meelmate-print\config.yaml` (token) → zip the folder for cafes.

## Already here

| Path | Role |
|------|------|
| `cafe\*.bat` | Test Print / Install & Start / Stop / Uninstall |
| `config.example.yaml` | Template |
| `requirements.txt` | Same deps as Mac |
| `build.ps1` | PyInstaller onedir (run after copying source) |

Do not build Windows from this Mac — build on Windows.
