# MeelMate — testing & quality gates

**Since 2026-10-25 GitLab CI runs no tests** (`.gitlab-ci.yml` has one job: deploy on the droplet
with our own runner, so no shared-runner compute minutes). **Run these gates on the dev machine
before every push to `v2/foundation`** — nothing after the push catches a failing test:

| Gate | Local command |
|------|---------------|
| Web lint (ESLint 9 flat config) | `cd web && npm run lint` |
| Web types | `cd web && npm run typecheck` (then `git checkout web/tsconfig.tsbuildinfo`) |
| Web unit tests (Vitest) | `cd web && npm test` |
| Web e2e smoke (Playwright) | `cd web && npm run e2e` (needs the Docker stack) |
| Backend gates (migrations check, `check`, `check --deploy`, full suite) | `scripts/ci/backend_checks.sh`, or `docker exec -e DJANGO_DB_NAME=<own> meelmate-api-1 python manage.py test` (serial) |

What the deploy still checks on the droplet, before it touches the live site
(`scripts/ci/deploy_staging.sh`, `docs/v2/deploy/CI_CD.md`): the images build (a real compile
error stops it; `next build` skips its own type check + lint there), Django settings
(`check --deploy`, errors only), no model change without a migration file, the migration plan,
the migration itself (in a one-off container), and after the switch `/health/ready/` + web —
a failed start rolls back to the images that were serving.

## Web (`web/`)

```bash
cd web
npm ci
npm run lint           # errors fail; warnings are a backlog (a11y, exhaustive-deps, unused vars)
npm run typecheck      # tsc --noEmit
npm test               # vitest run (jsdom); npm run test:watch while coding
npm run test:coverage  # v8 coverage of src/lib → web/coverage/
```

- Lint config: `web/eslint.config.mjs` (`@next/eslint-plugin-next` core-web-vitals, `typescript-eslint`, `react-hooks`, `jsx-a11y`). `next lint` is deprecated, don't use it.
- Unit tests live in `web/tests/unit/*.test.ts` (or `src/**/*.test.ts`). The `@/` alias works the same as in tsconfig. `fake-indexeddb` is loaded globally, so Dexie (POS offline outbox) runs in memory.
- What's covered: `lib/datetime`, `lib/roles`, `lib/tenantHost` (host/slug helpers), `lib/apiCore` error mapping (401/403/429/network/non-JSON through the POS client with a mocked `fetch`), and `lib/pos/offline/outbox` (per-user and per-tenant scoping, flush lock, stuck `syncing` recovery, 401/4xx/network handling, provisional invoice rewrite, order.create dedupe).
- Vitest 5 needs Node ≥ 22.12.

### E2E smoke (Playwright)

Runs against the **running** stack (`docker compose up -d`): web `http://localhost:3000`, API `http://localhost:8000`. Use `localhost`, not `127.0.0.1`: another project may be bound to `127.0.0.1:8000`.

```bash
cd web
npx playwright install chromium   # once
npm run e2e                       # list reporter; traces/screenshots of failures in web/test-results/
npx playwright show-trace web/test-results/<test>/trace.zip
```

- `e2e/global-setup.ts` checks the stack is up, runs `bootstrap_pos_demo`, and creates/resets **test-only** users `e2e_mgr` / `e2e_cash` / `e2e_kitchen` in `democafe` (password in `e2e/fixtures.ts`, override with `E2E_PASSWORD`). The demo owner's password is never used or changed. Set `E2E_SKIP_SEED=1` to skip seeding (the users must already exist).
- Specs: `pos-flow.spec.ts` (login → floor → table or takeaway → item → send kitchen → bill → cash → receipt, then the KDS shows the ticket), `admin.spec.ts` (manager login → dashboard), `security-headers.spec.ts` (CSP / XFO / nosniff / HSTS on `/pos/login`).
- The `web` container is a production build from the last `docker compose build web`. After UI changes, rebuild it first or the smoke tests the old UI.
- Each POS run creates and closes one real order in the dev DB.
- Login throttle is 10/min per IP. The suite does 3 logins, so don't loop it quickly.

## Backend (`backend/`)

```bash
scripts/ci/backend_checks.sh                 # all gates, inside the Compose api container
scripts/ci/backend_checks.sh --skip-tests    # migrations + checks only (fast)
TEST_DB=test_mine scripts/ci/backend_checks.sh
COVERAGE=1 scripts/ci/backend_checks.sh      # only if `coverage` is installed in the image
TEST_ARGS="apps.billing" scripts/ci/backend_checks.sh
```

Gates (all of them run and the failures are summarised at the end):
1. `makemigrations --check --dry-run --noinput`: fails when a model change has no migration.
2. `check --fail-level WARNING` with dev settings.
3. `check --deploy --fail-level WARNING` with production settings. Locally this runs in a throw-away container from the api image, with `local_settings.docker.server.example.py` mounted as `local_settings.py` and dummy strong `DJANGO_SECRET_KEY` / `POSTGRES_PASSWORD`. Settings refuse placeholder secrets when `PRODUCTION=True`, so the dummies follow that policy. They are never deployed.
4. `manage.py test` on its own DB (`DJANGO_TEST_DB_NAME`, default `test_ci_checks`). Concurrent runs (agents, shards) must each use a different name.

Running tests directly:

```bash
docker compose exec -T -e DJANGO_TEST_DB_NAME=test_<you> api python manage.py test
```

In CI (`--direct`, or `CI=true`) the script runs `python manage.py` in `backend/`, with Postgres 18 and Redis 8 services aliased `db` / `redis`. The job copies `local_settings.docker.example.py` for tests and swaps in the server template only for the deploy check.
