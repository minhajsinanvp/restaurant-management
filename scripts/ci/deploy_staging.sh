#!/usr/bin/env bash
# Deploy MeelMate on the droplet with docker-compose.prod.yml — docs/v2/OPS.md "Deploy".
# Run ON the droplet (GitLab shell runner tag `meelmate`, or by hand as the deploy user).
#
#   scripts/ci/deploy_staging.sh                      # deploy origin/staging (CI: $CI_COMMIT_SHA)
#   DEPLOY_REF=<sha|tag> scripts/ci/deploy_staging.sh # ROLLBACK / pin: deploy exactly that commit
#
# Steps: sync git → preflight (.env.prod, local_settings, DB volume, no legacy dev stack)
#   → build images (old containers keep serving) → pre-deploy backup (DB dump tagged with the
#   new SHA) → migrate in a one-off container (a failure stops here; the old release keeps
#   serving) → `up -d` → smoke: /health/ready/ must be 200 and report the new release, web
#   must answer → record in .git/meelmate-deploys.log.
# Rollback = the same script with DEPLOY_REF=<previous sha> (printed at the end of every
# deploy, and listed in .git/meelmate-deploys.log). Migrations are NOT reversed — see OPS.md.
#
# Env: DEPLOY_DIR (/home/meelmate/code) · DEPLOY_BRANCH (staging) · DEPLOY_REF
#      SKIP_SYNC=1 (deploy the current checkout) · SKIP_BACKUP=1 · RELOAD_CADDY=1
#      ALLOW_NEW_DB=1 (first install: no existing Postgres volume) · SMOKE_TIMEOUT (180)
#      SMOKE_PUBLIC_URL (e.g. https://api.meelmate.in/health/ready/, warn-only)
#      BUILD_PULL=1 (also pull newer base images: security updates)
set -euo pipefail

main() {
  local deploy_dir="${DEPLOY_DIR:-/home/meelmate/code}"
  local branch="${DEPLOY_BRANCH:-staging}"
  local ref="${DEPLOY_REF:-${CI_COMMIT_SHA:-origin/${branch}}}"
  step() { printf '\n==> %s\n' "$*"; }
  die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

  [[ -d "${deploy_dir}/.git" ]] || die "${deploy_dir} is not a git checkout."
  cd "${deploy_dir}"
  local prev_sha
  prev_sha="$(git rev-parse --short HEAD 2>/dev/null || echo none)"

  # --- 1. sync ---------------------------------------------------------------
  if [[ "${SKIP_SYNC:-0}" != "1" && "${_MM_DEPLOY_SYNCED:-0}" != "1" ]]; then
    step "sync ${branch} -> ${ref}"
    local self_before
    self_before="$(sha256sum scripts/ci/deploy_staging.sh 2>/dev/null | cut -d' ' -f1 || true)"
    git fetch --prune origin
    git checkout -q "${branch}"
    git reset -q --hard "${ref}"
    # Run the deploy logic of the commit being deployed, not the one that started us.
    if [[ "$(sha256sum scripts/ci/deploy_staging.sh | cut -d' ' -f1)" != "${self_before}" ]]; then
      step "deploy script changed in ${ref}; re-running the new version"
      exec env _MM_DEPLOY_SYNCED=1 _MM_PREV_SHA="${prev_sha}" bash scripts/ci/deploy_staging.sh
    fi
  fi
  prev_sha="${_MM_PREV_SHA:-${prev_sha}}"
  local sha
  sha="$(git rev-parse --short HEAD)"
  export SENTRY_RELEASE="${sha}"
  # Rollback target = last successfully deployed commit other than this one (CI resets the
  # checkout before calling us, so the pre-sync HEAD is not reliable).
  local history=".git/meelmate-deploys.log" last_ok
  last_ok="$( { grep -o 'deployed=[^ ]*' "${history}" 2>/dev/null || true; } | cut -d= -f2 | grep -vx "${sha}" | tail -1 || true)"
  prev_sha="${last_ok:-${prev_sha}}"

  # --- 2. preflight -------------------------------------------------------------
  step "preflight"
  docker info >/dev/null 2>&1 || die "docker daemon not reachable (is Docker running? is this user in the docker group?)"
  [[ -f .env.prod ]] || die "missing .env.prod (cp .env.prod.example .env.prod; docs/v2/OPS.md)"
  [[ -f backend/config/local_settings.py ]] || \
    die "missing backend/config/local_settings.py (cp backend/config/local_settings.docker.server.example.py ...)"
  env_value() { { grep -E "^$1=" .env.prod || true; } | tail -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//'; }
  local project
  project="$(env_value COMPOSE_PROJECT_NAME)"
  project="${project:-meelmate}"
  dc() { docker compose -p "${project}" -f docker-compose.prod.yml --env-file .env.prod "$@"; }
  dc config --quiet || die "docker-compose.prod.yml / .env.prod invalid (see message above)"

  # The DB volume is "<project>_meelmate_pg". Refuse to start an empty database next to an
  # existing one (e.g. an older stack created as project "code").
  local volume="${project}_meelmate_pg"
  if ! docker volume inspect "${volume}" >/dev/null 2>&1; then
    local others
    others="$(docker volume ls -q | grep -E '_meelmate_pg$' || true)"
    if [[ "${ALLOW_NEW_DB:-0}" != "1" ]]; then
      die "Postgres volume ${volume} does not exist.${others:+ Found: ${others//$'\n'/ }. Set COMPOSE_PROJECT_NAME=<prefix> in .env.prod to reuse it.} First install? ALLOW_NEW_DB=1."
    fi
    printf 'warn: creating a NEW empty database volume %s (ALLOW_NEW_DB=1)\n' "${volume}"
  fi

  # The legacy dev-style stack (docker-compose.yml) publishes 8000/3000/5432 too.
  local legacy
  legacy="$(docker ps --filter "label=com.docker.compose.project.working_dir=${deploy_dir}" \
    --format '{{.Label "com.docker.compose.project"}} {{.Label "com.docker.compose.project.config_files"}}' \
    | grep -v 'docker-compose.prod.yml' | awk '{print $1}' | sort -u || true)"
  if [[ -n "${legacy}" ]]; then
    die "legacy dev compose stack still running (project: ${legacy//$'\n'/ }). One-time switch: docker compose -p <project> -f docker-compose.yml stop  (keeps volumes; docs/v2/OPS.md 'First switch')"
  fi

  # --- 3. build (current containers keep serving) --------------------------------
  step "build images @ ${sha}"
  dc build ${BUILD_PULL:+--pull} migrate web

  # --- 4. pre-deploy backup ---------------------------------------------------------
  if [[ "${SKIP_BACKUP:-0}" == "1" ]]; then
    printf 'warn: pre-deploy backup skipped (SKIP_BACKUP=1)\n'
  elif [[ -n "$(dc ps -q --status running db 2>/dev/null)" ]]; then
    step "pre-deploy backup"
    dc run --rm --no-deps -T backup bash /opt/ops/backup.sh --tag "predeploy-${sha}" --no-media --no-prune \
      || die "pre-deploy backup failed — not deploying (SKIP_BACKUP=1 to override)"
  else
    printf 'note: db not running yet, no pre-deploy backup\n'
  fi

  # --- 5. migrate, then start -------------------------------------------------------
  # Migrate in a one-off container FIRST: `up` would replace the running api / worker / beat
  # containers before the gated `migrate` service even runs, so a broken migration there
  # means downtime. Here a failure leaves the old release serving untouched.
  step "migrate (the running release keeps serving until this succeeds)"
  dc up -d --no-build --wait db redis
  if ! dc run --rm --no-deps -T migrate; then
    die "migration failed — nothing was restarted, ${prev_sha:-the previous release} is still serving. Fix forward, or roll back the checkout: DEPLOY_REF=${prev_sha} $0"
  fi
  step "up"
  if ! dc up -d --no-build --remove-orphans; then
    dc logs --tail 80 migrate api || true
    die "up failed. Rollback: DEPLOY_REF=${prev_sha} $0"
  fi

  # --- 6. smoke -----------------------------------------------------------------------
  step "smoke"
  local api_port web_port deadline body=""
  api_port="$(env_value API_HOST_PORT)"; api_port="${api_port:-8000}"
  web_port="$(env_value WEB_HOST_PORT)"; web_port="${web_port:-3000}"
  deadline=$(( $(date +%s) + ${SMOKE_TIMEOUT:-180} ))
  until body="$(curl -fsS -m 5 "http://127.0.0.1:${api_port}/health/ready/" 2>/dev/null)" \
        && [[ "${body}" == *"\"release\":\"${sha}\""* ]]; do
    if (( $(date +%s) > deadline )); then
      dc ps || true
      dc logs --tail 60 api || true
      die "api not ready on release ${sha} after ${SMOKE_TIMEOUT:-180}s (last: ${body:-no response}). Rollback: DEPLOY_REF=${prev_sha} $0"
    fi
    sleep 3
  done
  printf 'api ready: %s\n' "${body}"
  until curl -fsS -m 5 -o /dev/null "http://127.0.0.1:${web_port}/" 2>/dev/null; do
    if (( $(date +%s) > deadline )); then
      dc logs --tail 60 web || true
      die "web not answering on :${web_port}. Rollback: DEPLOY_REF=${prev_sha} $0"
    fi
    sleep 3
  done
  printf 'web ok\n'
  if [[ -n "${SMOKE_PUBLIC_URL:-}" ]]; then
    curl -fsS -m 10 -o /dev/null -w "public %{http_code}\n" "${SMOKE_PUBLIC_URL}" \
      || printf 'warn: public smoke %s failed (Caddy / DNS?)\n' "${SMOKE_PUBLIC_URL}"
  fi

  if [[ "${RELOAD_CADDY:-0}" == "1" ]]; then
    sudo -n systemctl reload caddy || printf 'warn: caddy reload failed (sudo NOPASSWD?)\n'
  fi

  # --- 7. record + tidy ---------------------------------------------------------------
  printf '%s deployed=%s previous=%s ref=%s by=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${sha}" "${prev_sha}" \
    "${ref}" "${GITLAB_USER_LOGIN:-${USER:-?}}" >> "${history}"
  docker image prune -f >/dev/null 2>&1 || true
  dc ps
  step "deployed ${sha} (previous ${prev_sha}). Rollback: DEPLOY_REF=${prev_sha} scripts/ci/deploy_staging.sh"
}

main "$@"
exit
