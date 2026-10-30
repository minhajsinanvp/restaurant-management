# Tenant lifecycle — MeelMate ERP V2

What a shop can do depending on its `Tenant.status` and trial date. Enforced server-side in the
default permission (`apps.core.permissions.IsTenantMember`, which every `tenant_permission(...)`
subclasses), in `IsAuthenticatedUser` (`auth/me`, `auth/logout`, …) and for the print agent.
Source of truth in code: `backend/apps/core/lifecycle.py`.

## Access modes

| `Tenant.status` | Condition | Access mode | Error on blocked calls |
|---|---|---|---|
| `active` | — (no trial date since 2026-10-31; `paid_until` is a reminder, never a lock, ops-admin.md § Yearly plan) | `full` | — |
| `trial` | `trial_ends_at` is null or in the future | `full` | — |
| `trial` | `trial_ends_at <= now` (beat task has not flipped it yet) | `read_only` | 403 `subscription_expired` |
| `expired` | — | `read_only` | 403 `subscription_expired` |
| `suspended` | — | `suspended` | 403 `tenant_suspended` |

Error envelope (exact codes — the web app maps them):

```json
{ "ok": false,
  "error": { "code": "tenant_suspended",
             "message": "This shop is suspended. Contact MeelMate support to restore access.",
             "details": { "detail": "…" } },
  "meta": { "request_id": "…" } }
```

```json
{ "ok": false,
  "error": { "code": "subscription_expired",
             "message": "Your MeelMate trial or subscription has ended. The shop is read-only until it is renewed.",
             "details": { "detail": "…" } },
  "meta": { "request_id": "…" } }
```

Order of checks: authentication (401) → shop resolved (400 `tenant_required`) → membership
(403 `tenant_mismatch`) → **lifecycle** → role (403 `role_forbidden`) → plan feature. A token of
shop A on shop B is still `tenant_mismatch`, never a lifecycle error.

## Suspended

Everything is blocked with 403 `tenant_suspended` except:

| Endpoint | Why |
|---|---|
| `POST /auth/login/` | public; returns **403 `tenant_suspended`** (no token issued) when the credentials are valid. Wrong credentials stay 401 `auth_failed`, so status is not revealed to strangers. |
| `POST /auth/handoff/redeem/` | public; same rule (code is burnt, 403 `tenant_suspended`) |
| `POST /auth/logout/`, `POST /auth/logout-all/` | let a device sign out |
| `GET /auth/me/` | lets the UI learn why (`access.mode = "suspended"`) |

Tokens are **not** revoked on suspension; lifting it (ops sets `status=active`/`trial`) restores
every signed-in device.

## Read-only (trial ended / expired)

All `GET` / `HEAD` / `OPTIONS` calls work (menu, bills history, reports, Z reports, stock,
audit). Writes return 403 `subscription_expired`, except this allowlist (URL names in
`READ_ONLY_ALLOWED_WRITES`):

| Endpoint | URL name | Why |
|---|---|---|
| `POST /auth/logout/`, `POST /auth/logout-all/` | `auth-logout`, `auth-logout-all` | sign out |
| `POST /auth/password/` | `auth-password` | account security |
| `DELETE /auth/devices/<id>/` | `auth-device-detail` | revoke a lost device |
| `DELETE /staff/<id>/devices/[<device_id>/]` | `staff-devices`, `staff-device-detail` | owner revokes a lost device |
| `POST /auth/handoff/` | `auth-handoff` | move POS → Admin to read reports |
| `POST /auth/manager-approval/` | `auth-manager-approval` | cash-variance approval at day close |
| `POST /cashdesk/sessions/current/close/` | `cashdesk-close` | **day close / Z report** so the owner can close out cash |
| `POST /shifts/clock-out/` | `shifts-clock-out` | staff can end the shift |
| `POST /billing/invoices/<id>/receipt/print/` | `billing-receipt-print` | receipt print |
| `POST /billing/invoices/<id>/reprint/` | `billing-invoice-reprint` | duplicate copy |
| `POST /billing/credit-notes/<id>/reprint/` | `billing-credit-note-reprint` | duplicate copy |
| `POST /print-jobs/<id>/ack/`, `POST /print-jobs/agent/heartbeat/` | `print-jobs-ack`, `print-agent-heartbeat` | print agent keeps printing queued slips |
| `POST /print-jobs/<id>/retry/`, `POST /print-jobs/retry/` | `print-jobs-retry`, `print-jobs-retry-bulk` | re-print failed slips |
| `POST /print-jobs/drawer/open/` | `print-drawer-open` | open the cash drawer to count it at close |

Not allowed (examples): new orders/bills/payments, menu/stock/staff/tax edits, cash in/out,
opening a new cash session, sync uploads, onboarding dismiss, manager PIN change.

Login still works in read-only mode (owner signs in to read, close the day and renew).

**Offline clients:** a queued write that comes back 403 `subscription_expired` must stay in the
outbox (not be discarded) so it can replay after renewal; show the renew banner instead.

## `GET /auth/me/` → `access`

Additive block (login response shape is unchanged):

```
access: {
  mode: "full" | "read_only" | "suspended"
  reason: null | "trial_ended" | "subscription_expired" | "suspended"
  trial_ends_at: ISO datetime | null
}
```

## Print agent

`PrintAgent <token>` calls follow the same table: suspended → 403 `tenant_suspended` on poll /
ack / heartbeat; read-only → poll, ack and heartbeat keep working.

## Not affected

Ops / superadmin endpoints (`IsPlatformSuperuser`), `/health/`, public shop resolve and
enquiry. Ops can still preview, seed, change status and extend the trial of any shop
(`PATCH /ops/tenants/<id>/ {trial_days}` moves `expired` back to `trial`).

## Background job — trial expiry

`apps.core.tasks.expire_trials` (Celery beat, hourly, `config/celery.py`): every
`status="trial"` tenant with `trial_ends_at <= now` → `status="expired"`, row locked with
`select_for_update`, one `AuditLog` row per shop (`action="tenant.trial_expired"`,
`object_type="tenant"`, payload `{from, to, trial_ends_at}`). Idempotent: a second run finds
nothing. Enforcement does not wait for the task (a passed `trial_ends_at` is already read-only).
