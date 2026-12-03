# MeelMate — production operations runbook

One DigitalOcean droplet runs everything with `docker-compose.prod.yml`. Host Caddy terminates TLS
in front of it. This page is the runbook. `DOCKER.md` is the short cheat sheet, and CI runner setup
is in `docs/v2/deploy/CI_CD.md`.

```text
             Internet ──► Caddy (host, :80/:443, TLS, /media/ from disk)
                            │ api.meelmate.in          │ meelmate.in, *.meelmate.in
                            ▼                          ▼
                 127.0.0.1:8000 api (gunicorn)   127.0.0.1:3000 web (Next.js)
                            │
     ┌──────────┬───────────┼───────────┬──────────────┐
     ▼          ▼           ▼           ▼              ▼
   db (pg18)  redis (auth)  worker                  backup ──► /var/backups/meelmate ──► Spaces (optional)
   (internal) (internal)    (celery + beat, 1 only)  (daily dump + weekly restore drill)
```

| Service | What | Healthcheck | Restart |
|---|---|---|---|
| `db` | Postgres 18, volume `<project>_meelmate_pg`, not published | `pg_isready` every 30 s | unless-stopped |
| `redis` | Redis 8, `--requirepass`, AOF, not published | `PING` every 30 s | unless-stopped |
| `migrate` | one-shot `manage.py migrate`. If it fails, api/worker do not start. The deploy script runs it before replacing any container (§4) | — | no |
| `api` | gunicorn `(2*CPU+1)` workers, `127.0.0.1:8000` | `curl /health/` (liveness) every 30 s | unless-stopped |
| `worker` | `celery -A config worker -B`: tasks in `apps/*/tasks.py` **and** beat (schedule in `config/celery.py`) in one container. **Run exactly one.** | alive file touched in the last 2 min (`WorkerAliveFile`) + schedule file written in the last 10 min | unless-stopped |
| `backup` | `scripts/ops/backup_loop.sh` (daily dump, weekly restore drill) | `backup_health.sh` (last run ok and < 26 h old) | unless-stopped |
| `web` | Next.js standalone (node:22-alpine, runs as non-root `node`), `127.0.0.1:3000` | busybox `wget /favicon.ico` every 60 s | unless-stopped |

Health checks are deliberately light (2026-10-31): the droplet has 1 CPU / 1 GB, and the old
checks started a new Python, Node or Django process every 5-60 s (`celery inspect ping` took
3-5 s each). `start_interval` keeps the checks every 2-3 s while a container starts, so
`up --wait` and the deploy stay fast. Beat runs inside the worker (`-B`) to save a container and
a Python process; the deploy's `up --remove-orphans` removes an old `beat` container.

Every container logs JSON to stdout. The json-file driver rotates at 10 MB × 5 per container.

---

## 1. First-time droplet setup

**Size:** api + web + worker + beat + Postgres need about 1.3 GB of RAM. Use **2 GB** (`s-1vcpu-2gb`)
or bigger. On 1 GB, add swap and set `CELERY_CONCURRENCY=1` and `GUNICORN_WORKERS=2`.

```bash
ssh meelmate                                    # as root
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
apt-get update && apt-get install -y docker.io docker-compose-v2 git curl ufw
systemctl enable --now docker
ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443/tcp && ufw --force enable
# Docker publishes ports past ufw. The prod compose binds only 127.0.0.1, so nothing else is exposed.
# Never use the dev docker-compose.yml here: it publishes 5432/6379 on 0.0.0.0.

id meelmate >/dev/null 2>&1 || useradd -m -s /bin/bash meelmate
usermod -aG docker meelmate
mkdir -p /var/backups/meelmate /srv/meelmate/media
chown -R meelmate:meelmate /srv/meelmate        # api writes as root inside the container; caddy reads
chmod 755 /srv /srv/meelmate /srv/meelmate/media
```

**DNS** (DigitalOcean → Networking → Domains → `meelmate.in`): create A records for `@`, `api`, `www`
and `*`, all pointing to the droplet IP.

**Code + config** (as `meelmate`):

```bash
git clone -b staging git@gitlab.com:minhajsinan/meelmate.git /home/meelmate/code
cd /home/meelmate/code
cp backend/config/local_settings.docker.server.example.py backend/config/local_settings.py
cp .env.prod.example .env.prod && chmod 600 .env.prod
python3 -c "import secrets; print(secrets.token_urlsafe(64))"   # DJANGO_SECRET_KEY
python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # POSTGRES_PASSWORD, REDIS_PASSWORD
nano .env.prod      # fill the required keys; MEDIA_DIR=/srv/meelmate/media
ALLOW_NEW_DB=1 SKIP_SYNC=1 scripts/ci/deploy_staging.sh          # first install only
```

Then set up Caddy (§3), Sentry and the uptime monitor (§7), and the GitLab runner (`CI_CD.md` §C–D).

### `.env.prod` keys

| Key | Required | Notes |
|---|---|---|
| `DJANGO_SECRET_KEY` | yes | ≥ 50 random chars. Settings refuse placeholders when `PRODUCTION` |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | yes | Password only applies when the volume is created (see §2 for an existing DB) |
| `REDIS_PASSWORD` | yes | Used by Redis `requirepass`, the Celery broker URL and the Django cache |
| `COMPOSE_PROJECT_NAME` | no | Defaults to `meelmate`. The DB volume is `<project>_meelmate_pg` |
| `MEDIA_DIR` | no | Host media dir, shared by api, worker, backup (read-only) and Caddy. Use `/srv/meelmate/media` |
| `API_HOST_PORT` / `WEB_HOST_PORT` | no | `8000` / `3000`, bound to 127.0.0.1 |
| `GUNICORN_WORKERS` / `GUNICORN_TIMEOUT` / `CELERY_CONCURRENCY` | no | Memory knobs |
| `DJANGO_CONN_MAX_AGE` | no | Seconds each worker keeps its Postgres connection. Empty = 60 (settings default, 2026-12-03 call audit); `0` = a new connection per request, as before. A value in `local_settings.py` DATABASES wins when this is empty |
| `NEXT_PUBLIC_API_BASE` / `NEXT_PUBLIC_TENANT_BASE_DOMAIN` | no | Web build args, baked in at build time. The web image no longer defaults the API base to 127.0.0.1; an empty value means same-origin `/api/v1` through Caddy |
| `SENTRY_DSN` / `SENTRY_ENVIRONMENT` / `SENTRY_TRACES_SAMPLE_RATE` | no | Backend Sentry. Empty DSN turns it off. `SENTRY_RELEASE` (git SHA) is set by the deploy script. The web `NEXT_PUBLIC_BUILD_ID` (service-worker version and frontend release) is the `web/` tree hash `w…` (`WEB_BUILD_ID`), so an unchanged web app keeps its cached image |
| `NEXT_PUBLIC_SENTRY_DSN` | no | Frontend Sentry, baked in at build time; empty = off. Its environment comes from `SENTRY_ENVIRONMENT` |
| `NEXT_PUBLIC_DISABLE_SW` | no | Service-worker kill switch. `1` makes the next web build unregister every installed service worker (§4) |
| `BACKUP_*`, `RESTORE_TEST_*` | no | See §5 |

Production also needs `backend/config/local_settings.py`, copied from the server example. It sets
`PRODUCTION = True`, hosts, CORS/CSRF origins, the Redis broker/cache URLs with the password, and
`NUM_PROXIES = 1`.

---

## 2. First switch from the legacy dev-style stack (one time)

The droplet used to run `docker-compose.yml` through `server_restart.sh`. Switch it once, by hand:

```bash
cd /home/meelmate/code && git pull --ff-only origin staging
docker volume ls | grep meelmate_pg          # e.g. code_meelmate_pg  (project "code")
#   → put COMPOSE_PROJECT_NAME=code in .env.prod so the prod stack reuses that volume
docker compose ps                            # note the legacy project name
docker compose exec db psql -U meelmate -d meelmate \
  -c "ALTER USER meelmate PASSWORD '<POSTGRES_PASSWORD from .env.prod>';"
# media: move uploads out of the checkout so Caddy can read them
sudo cp -a backend/media/. /srv/meelmate/media/ && echo 'MEDIA_DIR=/srv/meelmate/media' >> .env.prod
# backup first (old image has no pg_dump; use the postgres container)
docker compose exec -T db pg_dump -U meelmate -Fc meelmate > /var/backups/meelmate/pre-switch.dump
docker compose stop                          # stop (not down -v): the volume stays
SKIP_SYNC=1 scripts/ci/deploy_staging.sh
```

At the same time, install the new Caddyfile (§3). From now on Django **does not serve `/media/`**.
`DJANGO_SERVE_MEDIA=1` in the api environment is a temporary escape hatch only.
`server_restart.sh`, `backend_restart.sh` and `frontend_restart.sh` now refuse to run on a host
that has a `.env.prod`.

---

## 3. Caddy

`deploy/Caddyfile.example` does the following:
- Proxies `api.meelmate.in` to the api, and `meelmate.in` plus `*.meelmate.in` to the web app.
- Proxies `/api/*` and `/health/*` on the web hosts to the api, for same-origin builds.
- Serves `/media/*` from disk. Only `jpg/jpeg/png/webp/gif/avif` are served, with a 7-day cache,
  `nosniff` and a sandboxing CSP. Everything else under `/media/` gets a 404, so uploads are never
  executed or rendered.
- Applies zstd/gzip compression and caps request bodies at 20 MB.
- Uses `lb_try_duration` so a deploy restart does not return 502.
- Sets HSTS/nosniff/Referrer/XFO only when the upstream did not set them, using the same values
  as Django and `web/next.config.ts`.
- Writes access logs that drop `Authorization`, `Cookie` and `X-Manager-Approval`.

The wildcard certificate for `*.meelmate.in` needs a DNS-01 challenge, which means a Caddy build
with the DigitalOcean DNS module:

```bash
sudo apt-get install -y caddy                  # official Caddy apt repo
sudo caddy add-package github.com/caddy-dns/digitalocean
sudo apt-mark hold caddy                       # apt upgrades would drop the plugin; upgrade with `caddy upgrade`
sudo systemctl edit caddy                      # add:
#   [Service]
#   Environment=DO_AUTH_TOKEN=<DO API token, Domains write scope>
#   Environment=MM_MEDIA_ROOT=/srv/meelmate/media
#   Environment=MM_ACME_EMAIL=ops@meelmate.in
sudo cp deploy/Caddyfile.example /etc/caddy/Caddyfile
sudo mkdir -p /var/log/caddy && sudo chown caddy:caddy /var/log/caddy
sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy
```

If you can't add the plugin, remove the `tls { dns … }` block and list each café host explicitly.
Each one then gets its own HTTP-01 certificate. Later option: on-demand TLS with an `ask` endpoint
that returns 200 only for existing shop slugs. That endpoint does not exist yet.

**Attendance devices (`deploy/iclock.caddy`):** eSSL / ZKTeco devices push over plain HTTP
(old firmware has no TLS). The file adds an explicit `http://api.meelmate.in` site that proxies only
`/iclock/*` and redirects everything else to HTTPS. Install it once next to `stepup.caddy`:

```bash
sudo cp deploy/iclock.caddy /etc/caddy/iclock.caddy
echo 'import /etc/caddy/iclock.caddy' | sudo tee -a /etc/caddy/Caddyfile
sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy
curl -s -w ' [%{http_code}]\n' http://api.meelmate.in/iclock/cdata   # "SN required [400]" = reaches Django
```

Don't test with a made-up `?SN=`: an unknown serial is saved as a pending device (delete it in
Superadmin → Biometric).

Installed on the droplet 2026-10-27 00:37 IST, backup `/etc/caddy/Caddyfile.bak-iclock`. Checked
afterwards: every other host still redirects HTTP → HTTPS, `/health/ready/` ok. Undo:

```bash
sudo cp /etc/caddy/Caddyfile.bak-iclock /etc/caddy/Caddyfile && sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy
```

Device setup and the API are in `docs/v2/types/biometric.md`.

**Media permissions:** the api writes files `0644` and directories `0755`
(`FILE_UPLOAD_PERMISSIONS`). The `caddy` user needs `x` on every parent directory, which is why
media lives under `/srv/meelmate/media` and not under `/home/meelmate` (usually `0750`).

---

## 4. Deploy and rollback

**Normal deploy:** merge to `staging`. GitLab runs `deploy_staging` on the droplet runner, which
runs `git reset --hard $CI_COMMIT_SHA` and then `scripts/ci/deploy_staging.sh`. To deploy by hand:

```bash
cd /home/meelmate/code && scripts/ci/deploy_staging.sh            # origin/staging
```

The script runs these steps:
1. **Sync** to `DEPLOY_REF`. If the deploy script itself changed, it re-runs the new version.
2. **Preflight:**
   - `.env.prod`, `local_settings.py` and `compose config` are valid.
   - The DB volume exists. It refuses to create an empty DB next to an existing `*_meelmate_pg`.
   - No legacy dev stack is running.
3. **Keep the serving images** (the running api / web containers' images, tagged
   `*-rollback`), then **build** the api and web images. The running containers keep serving.
   The web image is stamped with the `web/` tree hash (`WEB_BUILD_ID`), so a deploy that changes
   no web file reuses the cached image; `next build` skips its type check + lint
   (`SKIP_BUILD_CHECKS=1`: they ran before the push, `docs/v2/TESTING.md`).
   **Checks in the new image** (one container, seconds): `check --deploy --fail-level ERROR`,
   `makemigrations --check` (a model change without its migration file stops the deploy) and
   `migrate --plan` in the log. A failure stops the deploy with nothing changed.
4. **Pre-deploy backup** `db/…-predeploy-<sha>.dump`. If it fails, the deploy stops.
5. **Migrate in a one-off container** (`compose run --rm migrate`) while the old release is still
   serving. If it fails, the deploy stops and nothing is restarted.
   - Don't rely on `up -d` for this. Compose replaces the api and worker containers before
     the gated `migrate` service runs, so a broken migration there means downtime (seen in the
     deploy drill).
   - Old code briefly runs on the new schema. Keep migrations backward compatible: add first,
     remove in a later release.
6. **`up -d`:** recreates the services that changed. The `migrate` service runs again as a no-op.
7. **Smoke test:** `/health/ready/` must return 200 with `"release":"<sha>"`, and web must answer.
   If `up` or the smoke test fails (after `SMOKE_TIMEOUT`, 180 s), the script **rolls back by
   itself**: the kept `*-rollback` images go back to the live tags, `up -d`, it waits until api
   and web answer, writes `failed=<sha> rolled_back_to=<sha>` to the deploy log and fails the job.
   The new release's migrations stay applied (see below). Each step prints the elapsed time.
8. **Record:** writes to `.git/meelmate-deploys.log` and prunes dangling images.

**Rollback** is the same script pinned to an earlier commit:

```bash
tail -5 .git/meelmate-deploys.log                       # deployed=<sha> previous=<sha>
DEPLOY_REF=<previous sha> scripts/ci/deploy_staging.sh
```

You can also use GitLab → Deployments → Environments → staging → **Re-deploy** on an older job,
which deploys that job's `$CI_COMMIT_SHA`. This only works for commits that already have this
deploy script.

Rollback does **not** reverse migrations. Old code usually runs fine on a schema with additive
migrations. If a migration has to be undone, do one of these:
- Before rolling back, with the new code still deployed:
  `scripts/ops/compose.sh run --rm --no-deps api python manage.py migrate <app> <previous_migration>`.
- Restore the `predeploy-<sha>` dump (§6).

**Bad service worker shipped** (POS tablets keep serving a broken cached shell): set
`NEXT_PUBLIC_DISABLE_SW=1` in `.env.prod` and redeploy. A plain code rollback is not enough,
because clients stay on the cached worker. The rebuilt web app unregisters every installed
service worker on its next load. After a fixed release is out, clear the variable and redeploy to
turn the PWA back on (`docs/v2/types/pwa.md`).

Single-service operations:
- `scripts/ops/compose.sh up -d --no-build api`
- `scripts/ops/compose.sh restart worker`
- `scripts/ops/compose.sh logs -f api`

---

## 5. Backups

The `backup` service runs `scripts/ops/backup.sh` daily at `BACKUP_HOUR:BACKUP_MINUTE` in
`BACKUP_TZ`. The default is 03:00 Asia/Kolkata. `BACKUP_HOUR=3,15` backs up twice a day. Each run:

- `pg_dump -Fc` produces `db/meelmate-<db>-<UTC stamp>.dump`. The script checks it with
  `pg_restore --list` and writes a `.sha256`.
- A media tarball goes to `media/meelmate-media-<stamp>.tar.gz`.
- Local files older than `BACKUP_RETENTION_DAYS` (14) are pruned. The newest dump is always kept.
- If `BACKUP_S3_BUCKET` is set, the files are uploaded to S3-compatible storage, and
  `BACKUP_S3_RETENTION_DAYS` prunes remote copies (or use a bucket lifecycle rule).
- Status is written to `last_status` and `last_success`. The script pings `BACKUP_HEARTBEAT_URL`
  on success and `<url>/fail` on failure.
- Dumps are `0600` and live in `BACKUP_HOST_DIR` (`/var/backups/meelmate`), outside the git
  checkout.

**Offsite (DigitalOcean Spaces):**
1. Create a **private** Space in the same region (e.g. `blr1`).
2. Create a Spaces access key limited to that bucket.
3. Set `BACKUP_S3_BUCKET`, `BACKUP_S3_ENDPOINT=https://blr1.digitaloceanspaces.com`,
   `BACKUP_S3_REGION=blr1` and both keys.
4. Add a lifecycle rule (e.g. expire after 35 days).

Dumps contain customer names, phones and GSTINs, so never make the bucket public. Client-side
encryption is a later item. Also enable DigitalOcean weekly droplet backups as a second layer.

**RPO** is the last backup (24 h by default, 12 h with two hours) plus the pre-deploy dumps. POS
clients keep unsynced orders in their offline outbox. Point-in-time recovery (WAL archiving with
WAL-G) is a later item.

```bash
scripts/ops/compose.sh exec backup bash /opt/ops/backup.sh --tag manual   # backup now
scripts/ops/compose.sh exec backup bash /opt/ops/backup_health.sh         # status
ls -lh /var/backups/meelmate/db | tail
scripts/ops/compose.sh exec backup python3 /opt/ops/s3.py ls meelmate/db/  # remote copies
```

---

## 6. Restore

`scripts/ops/restore.sh DUMP TARGET_DB` restores into a **named** database. `DUMP` is a path,
`latest`, `s3:latest` or `s3:<key>`. The script checks the sha256 and the archive, and refuses a
target that already exists unless you pass `--replace`.

**Inspect old data without touching production:**

```bash
scripts/ops/compose.sh exec backup bash /opt/ops/restore.sh latest meelmate_inspect
scripts/ops/compose.sh exec db psql -U meelmate -d meelmate_inspect
scripts/ops/compose.sh exec db psql -U meelmate -d postgres -c 'DROP DATABASE meelmate_inspect'
```

**Restore the live database.** The script refuses this without `--allow-live` and never drops the
live DB:

```bash
scripts/ops/compose.sh stop api worker                     # stop writers (web shows errors meanwhile)
scripts/ops/compose.sh exec backup bash /opt/ops/restore.sh /backups/db/<file>.dump meelmate --allow-live
#   → restores into meelmate_restore_<ts>, renames meelmate → meelmate_pre_restore_<ts>, then restored → meelmate
scripts/ops/compose.sh up -d --no-build                    # migrate runs, then api/worker
curl -fsS http://127.0.0.1:8000/health/ready/
# after verifying: DROP DATABASE meelmate_pre_restore_<ts>
```

**Disaster recovery onto a new droplet:**
1. Do §1 up to `.env.prod`, using the same `POSTGRES_*` values.
2. Run `ALLOW_NEW_DB=1 SKIP_SYNC=1 scripts/ci/deploy_staging.sh`.
3. Run `scripts/ops/compose.sh stop api worker`.
4. Run `scripts/ops/compose.sh exec backup bash /opt/ops/restore.sh s3:latest meelmate --allow-live`.
5. Fetch the newest `media/*.tar.gz` with `s3.py download`, then extract it into `MEDIA_DIR`:
   `tar -xzf … -C /srv/meelmate/media`.
6. Run `scripts/ops/compose.sh up -d --no-build`.
7. Repoint DNS.

### Restore drill

`scripts/ops/restore_test.sh` runs every week (`RESTORE_TEST_WEEKDAY`, default Sunday) after that
day's first backup. Run it by hand after any backup change:

```bash
scripts/ops/compose.sh exec backup bash /opt/ops/restore_test.sh          # latest local dump
scripts/ops/compose.sh exec backup bash /opt/ops/restore_test.sh s3:latest
```

It does the following:
1. Restores the dump into `restore_test_<ts>`.
2. Checks that the restored table count equals the archive's table count.
3. Checks tenants ≥ `RESTORE_TEST_MIN_TENANTS` (default 1) and that invoice numbers are unique.
4. Reports counts for users, invoices, payments, orders and migrations, next to the live DB.
5. Points Django at the scratch DB (`DJANGO_DB_NAME`, verified first), applies newer migrations
   (`migrate`), and requires zero unapplied migrations plus `manage.py check`.
6. Drops the scratch DB.
7. Exits non-zero on any failure and pings `RESTORE_TEST_HEARTBEAT_URL`.

---

## 7. Monitoring

| What | How |
|---|---|
| Errors (backend) | **Sentry**. Create a Django project and set `SENTRY_DSN` (and optionally `SENTRY_TRACES_SAMPLE_RATE=0.05`) in `.env.prod`, then deploy. Events are tagged `request_id`, `tenant`, `branch_id` and `release` (git SHA). PII is off and request bodies are not sent. Authorization, cookies, `X-Manager-Approval`, tokens, PINs, passwords and handoff codes are scrubbed (`backend/config/sentry.py`). Unhandled DRF errors are logged as `unhandled_api_exception` and reach Sentry |
| Errors (web) | Set `NEXT_PUBLIC_SENTRY_DSN` (a separate Sentry JavaScript project is fine), then redeploy because it is a build arg. Release = `NEXT_PUBLIC_BUILD_ID` (git SHA), environment = `SENTRY_ENVIRONMENT` |
| Uptime + public status page | **UptimeRobot** or **Better Stack**. Use a keyword monitor on `https://api.meelmate.in/health/ready/` (expects `"status":"ok"`, every 1–5 min) plus `https://meelmate.in/`. Publish their status page (e.g. `status.meelmate.in` CNAME). `/health/ready/` returns 503 when the DB, Redis or migrations are not OK, and never exposes hostnames or errors |
| Backups | Heartbeat monitors (healthchecks.io or Better Stack heartbeat). `BACKUP_HEARTBEAT_URL` expects a daily ping. `RESTORE_TEST_HEARTBEAT_URL` expects a weekly ping |
| Host | DigitalOcean Monitoring alerts: disk > 80 %, memory > 90 %, CPU > 90 % for 10 min |
| Containers | `scripts/ops/compose.sh ps`. Every service should be `healthy` and `migrate` should show `Exited (0)` |

Health endpoints (contract: `docs/v2/types/api-envelope.md`):
- `GET /health/` is liveness only, with no DB access. It is used by the compose healthcheck.
- `GET /health/ready/` is readiness. It returns per-check `status` and `ms`, plus `release`.

Both accept HEAD and are never redirected to HTTPS.

---

## 8. Logs

```bash
scripts/ops/compose.sh logs -f --tail 200 api            # JSON lines with request_id
scripts/ops/compose.sh logs --since 1h worker
scripts/ops/compose.sh logs api | grep '"request_id": "<X-Request-ID from the client>"'
sudo tail -f /var/log/caddy/meelmate-api.log            # access log (JSON, credentials removed)
journalctl -u caddy --since today                        # TLS / ACME problems
```

Every API response carries `X-Request-ID`. The POS can show it, and you can grep for it. Container
logs rotate at 10 MB × 5. Caddy logs rotate at 50 MiB × 10 (30 days).

---

## 9. Incident checklist

1. **Scope:** check the uptime monitor and Sentry. Is it all cafés or one tenant (Sentry `tenant`
   tag)? Is it the API or the web?
2. **State:**
   - Run `scripts/ops/compose.sh ps`.
   - Run `curl -s http://127.0.0.1:8000/health/ready/` to see which check fails.
   - Run `df -h` and `free -m`.
3. **Recent change?** Check `tail .git/meelmate-deploys.log`. If the deploy is bad, roll back (§4).
4. **DB:**
   - Check `scripts/ops/compose.sh logs --tail 100 db`.
   - Disk full? Prune old images/build cache (`docker system df`, `docker builder prune`).
     Never `down -v`.
5. **Redis or worker:** run `scripts/ops/compose.sh restart redis worker`. The API keeps
   working without Celery.
6. **Data damaged?** Stop writers and restore (§6). Keep the `_pre_restore_` copy until verified.
7. **Communicate:** post on the status page. Tell cafés to keep billing on the POS, since the offline
   outbox syncs later.
8. **Afterwards:** write a dated `LEARNING_LOG.md` entry. Add a test or alert so the same failure is
   caught earlier.

---

## 10. Celery

- **Worker:** `scripts/ops/compose.sh exec worker celery -A config inspect active` (or `registered`).
- **Run a task now:**
  `scripts/ops/compose.sh exec worker celery -A config call apps.core.tasks.expire_trials`.
- **Beat:** runs inside the single `worker` container (`-B`, since 2026-10-31; never scale the
  worker past 1). Its schedule (UTC) lives in `config/celery.py` and its state in
  `/tmp/celerybeat-schedule` inside the worker container. If beat is down, periodic jobs are only
  late; every task is idempotent.
- **Dev:** `docker compose --profile celery up -d worker beat` (dev keeps them separate).

## 11. Security notes

- **Secrets:** they live only in `.env.prod` (`chmod 600`) and are never committed. To rotate the
  Django key, change `DJANGO_SECRET_KEY` and deploy. This logs out web sessions only; API tokens
  are DB rows.
- **Network:** Postgres and Redis are never published. The api and web ports are bound to
  127.0.0.1.
- **Django admin:** optionally restrict `/admin/` by IP in the Caddyfile.
- **Settings check:** `scripts/ops/compose.sh run --rm --no-deps api python manage.py check --deploy`
  must stay clean. CI runs it as well (`scripts/ci/backend_checks.sh`).

## 12. Later (not done yet)

- S3/Spaces media storage (django-storages) instead of the shared disk.
- On-demand TLS `ask` endpoint.
- Non-root container user. Needs a media ownership migration.
- Client-side encrypted backups.
- WAL-G point-in-time recovery.
- Separate managed Postgres when there is more than one droplet.
