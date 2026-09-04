# OrderMate — Demo login credentials

Seeded by `python manage.py seed_demo` (local / demo only). **Do not use these in production.**

Restaurant: **Big Day Cafe** · code / slug: `bigdaycafe`

---

## Superadmin (Danvelo platform)

| Field | Value |
|-------|-------|
| Username | `superadmin` |
| Password | `superadmin123` |
| Restaurant code | *(none)* |

**Web:** http://localhost:3000/superadmin/login  
**API:** `POST /api/auth/superadmin-login`  
**Django admin:** http://localhost:8000/superadmin/

---

## Admin (restaurant owner — web)

| Field | Value |
|-------|-------|
| Username | `admin` |
| Password | `admin123` |
| Restaurant code | *(not required for web login)* |

**Web:** http://localhost:3000/login  
**API:** `POST /api/auth/login`

---

## Server web board (no sidebar)

| Field | Value |
|-------|-------|
| Username | `meera` |
| PIN | `1234` |
| Restaurant | `bigdaycafe` |

Serve board only — Served / Unserved, no prices, no admin menu. Use the server board login (separate from admin).

---

## Staff (mobile app)

Same restaurant: **bigdaycafe** · PIN **1234** for all demo staff.

| Username | Duty | App |
|----------|------|-----|
| `arjun` | Floor | Tables + Menu + Orders (see status, take new orders — no Taken/Served) |
| `meera` | Server | **Serve board only** (Served / Unserved) — no tables or menu |
| `ravi` | Kitchen | Tables + Menu + Kitchen tickets (tap ticket for full items) |

**API:** `POST /api/auth/staff-login`

---

## Quick copy

```
Superadmin  superadmin / superadmin123
Admin       admin / admin123          → admin login
Server web  meera / 1234              → server board login
Floor       arjun / 1234              mobile
Server      meera / 1234              mobile
Kitchen     ravi / 1234               mobile
```

## Reset / recreate

```bash
cd backend
USE_SQLITE=1 python manage.py seed_demo
```

Re-running seed updates these passwords/PINs if they were changed.
