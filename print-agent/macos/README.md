# MeelMate Print — macOS

Cafe Macs get **MeelMate Print.app** only (double-click dialogs). No Terminal, no `.command` scripts.

## Folder (source)

| File | Role |
|------|------|
| `config.example.yaml` | Template for a new shop |
| `config.yaml` | Shop token/API (**gitignored** — fill before pack) |
| `MeelMatePrint.applescript` | App UI (Test / Start / Stop) |
| `install_agent.sh` | LaunchAgent install |
| `stop_agent.sh` | LaunchAgent stop |
| `pack_app.sh` | Build `MeelMate Print.app` + zip |

## Build & ship

```bash
cd print-agent
# edit macos/config.yaml (api_base, tenant_slug, token)
./build_macos.sh
# → dist/MeelMate-Print-Mac.zip
```

Customer: unzip → drag app to Applications → right-click **Open** → Test Print → Start.

## Inside the .app (customer)

```
MeelMate Print.app/Contents/Resources/
  install_agent.sh
  stop_agent.sh
  agent/
    meelmate-print
    _internal/
    config.yaml
```

Nothing else (no README, no `.command`, no Windows files).
