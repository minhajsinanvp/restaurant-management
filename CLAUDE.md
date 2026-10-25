# MeelMate ERP V2 — Claude guide

Multi-tenant restaurant POS/ERP SaaS. India-first (Kerala pilot), global-ready. Branch `v2/foundation` (orphan; never merge into `staging` unless asked).

## Brain (read first, in this order)
1. `docs/v2/brain/BRAIN.md` — master overview, current status, production gap list & roadmap
2. `docs/v2/brain/CORE.md` — what each module already does (living)
3. `docs/v2/brain/ARCHITECTURE.md` · `TIERS.md` · `SOFTWARE_FIRST.md`
4. `docs/v2/brain/RESEARCH.md` — market + India compliance findings
5. `docs/v2/types/<module>.md` — API contracts (update before code)
6. `docs/v2/brain/LEARNING_LOG.md` — dated history; grep, don't read whole

## Layout
- `backend/` Django 5.2 + DRF, `/api/v1/`, Postgres 18, Redis 8, Python 3.13
- `web/` single Next.js 15 app: `/` hub · `/pos` · `/kds` · `/admin` · `/superadmin`
- `print-agent/` ESC/POS agent (macOS/Windows) · `meelmate-app/` (sibling repo) React Native POS
- `pos/` `kds/` `admin/` at top level are LEGACY — do not extend

## Specialist agents (`.claude/agents/`)
- `meelmate-frontend` — web/ UI, UX, PWA, a11y
- `meelmate-backend` — Django API, tenancy, billing/GST, security, deploy
- `meelmate-research` — competitors, compliance, integrations (read-only)
- `meelmate-shop-owner` — plays a small / medium / big Kerala shop using the app daily; checks bills vs reports, reports complaints (skill `restaurant-field-test`; local `ft-*` shops, never delete their data)

## Workflow
Explain → update `docs/v2/types/` → smallest slice → test → append `LEARNING_LOG.md` (`[CODE_FACT]`/`[DECISION]`/`[WORKAROUND]`) → tick gap in `BRAIN.md`.

## Never
- Hardcode plan checks (use `PlanFeature`) or currency symbols (use `currency_code`)
- Query tenant data without tenant scoping
- Mutate a closed invoice (use void/credit note + AuditLog)
- Commit `backend/config/local_settings.py` or secrets
