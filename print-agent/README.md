# Cashier print agent (shop PC)

Runs on the **cashier computer** (same Wi‑Fi/LAN as Epson). MealMate web stays on DigitalOcean. Waiter KOTs print from the mobile app — this agent only prints **customer bills**.

```
Browser (billing) → DigitalOcean API → PrintJob BILL QUEUED
                                              ↓
                         agent.py on cashier PC (poll)
                                              ↓
                         Epson 192.168.x.x:9100  ESC/POS
```

## Setup (Windows)

1. Install [Python 3.11+](https://www.python.org/downloads/) — tick **Add to PATH**.
2. Copy this `print-agent` folder to the cashier PC (Desktop is fine).
3. Copy `config.example.json` → `config.json`.
4. Edit `config.json`:
   - `api_base`: your live API, e.g. `https://meelmate.in/api`
   - `username` / `password`: **shop admin** login (same as web admin)
   - `fallback_printer_host`: Epson static IP (e.g. `192.168.1.51`)
5. In MealMate Admin → **Printers**, add cashier printer:
   - Host = Epson IP, Port = `9100`, Connection = `LAN`, **Purpose = CASHIER**
6. Double-click `run.bat` (or `python agent.py`).
7. Keep the window open during service (or set Task Scheduler to run at logon).

## Test

1. Agent shows `Logged in.`
2. Close a bill in admin web.
3. Agent logs `OK bill → 192.168.1.51:9100` and Epson prints.

## Notes

- PC must reach both internet (API) and printer IP (`ping 192.168.1.51`).
- No extra dependencies — uses Python stdlib only.
- Do not commit real `config.json` with passwords.
