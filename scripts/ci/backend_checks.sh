#!/usr/bin/env bash
# MeelMate backend quality gates.
#
#   1) makemigrations --check --dry-run   (no model change without a migration)
#   2) manage.py check                    (dev settings)
#   3) manage.py check --deploy           (production settings, dummy strong secrets)
#   4) manage.py test                     (own test DB, never the shared one)
#
# Modes
#   Local (default): runs inside the Compose `api` container; the deploy check runs in a
#     throw-away sibling container from the same image with the server settings template
#     mounted as local_settings.py (the dev container's local_settings is bind-mounted ro).
#       scripts/ci/backend_checks.sh
#       scripts/ci/backend_checks.sh --skip-tests
#       TEST_DB=test_mine scripts/ci/backend_checks.sh
#   Direct (--direct, or CI=true): runs `python manage.py` in backend/ of the current env
#     (GitLab job with postgres/redis services aliased `db` / `redis`).
#
# Env
#   TEST_DB        test database name (default: test_ci_checks)   → DJANGO_TEST_DB_NAME
#   COVERAGE=1     run tests under coverage (only if `coverage` is installed)
#   TEST_ARGS      extra args for `manage.py test` (e.g. "apps.billing --parallel 2")
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TEST_DB="${TEST_DB:-test_ci_checks}"
SKIP_TESTS=0
MODE="docker"
[[ "${CI:-}" == "true" ]] && MODE="direct"
for arg in "$@"; do
  case "$arg" in
    --direct) MODE="direct" ;;
    --docker) MODE="docker" ;;
    --skip-tests) SKIP_TESTS=1 ;;
    -h|--help) sed -n '2,24p' "$0"; exit 0 ;;
    *) echo "unknown arg: $arg" >&2; exit 2 ;;
  esac
done

# Dummy but policy-compliant production secrets (>= 50 chars, no placeholder markers,
# non-default DB password). Only used for the static deploy check; never deployed.
DEPLOY_SECRET="ci-deploy-check-$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))' 2>/dev/null || date +%s%N%s%N%s%N)"
DEPLOY_DB_PASSWORD="ci-deploy-check-db-password"
SERVER_SETTINGS="backend/config/local_settings.docker.server.example.py"

step() { printf '\n==> %s\n' "$*"; }
# Run every gate even if an earlier one fails, then exit non-zero with a summary.
FAILED=()
run() { "$@" || FAILED+=("$CURRENT"); }
gate() { CURRENT="$1"; step "$1"; }

if [[ "$MODE" == "docker" ]]; then
  cd "$ROOT"
  exec_api() { docker compose exec -T -e PYTHONDONTWRITEBYTECODE=1 "$@"; }
  API_IMAGE="$(docker compose images -q api 2>/dev/null | head -1)"
  [[ -n "$API_IMAGE" ]] || API_IMAGE="meelmate-api"

  gate "makemigrations --check --dry-run"
  run exec_api api python manage.py makemigrations --check --dry-run --noinput

  gate "check"
  run exec_api api python manage.py check --fail-level WARNING

  gate "check --deploy (production settings, sibling container)"
  run docker run --rm --entrypoint python \
    -v "$ROOT/backend:/app" \
    -v "$ROOT/$SERVER_SETTINGS:/app/config/local_settings.py:ro" \
    -e PYTHONDONTWRITEBYTECODE=1 \
    -e DJANGO_SECRET_KEY="$DEPLOY_SECRET" \
    -e POSTGRES_PASSWORD="$DEPLOY_DB_PASSWORD" \
    "$API_IMAGE" manage.py check --deploy --fail-level WARNING

  if [[ "$SKIP_TESTS" == "0" ]]; then
    if [[ "${COVERAGE:-0}" == "1" ]] && exec_api api python -c "import coverage" 2>/dev/null; then
      gate "test under coverage (DB: $TEST_DB)"
      # shellcheck disable=SC2086
      run exec_api -e DJANGO_TEST_DB_NAME="$TEST_DB" api \
        sh -c "coverage run --source=apps manage.py test --noinput ${TEST_ARGS:-} && coverage report --skip-empty | tail -1"
    else
      gate "test (DB: $TEST_DB)"
      # shellcheck disable=SC2086
      run exec_api -e DJANGO_TEST_DB_NAME="$TEST_DB" api python manage.py test --noinput ${TEST_ARGS:-}
    fi
  fi
else
  cd "$ROOT/backend"
  export PYTHONDONTWRITEBYTECODE=1

  gate "makemigrations --check --dry-run"
  run python manage.py makemigrations --check --dry-run --noinput

  gate "check"
  run python manage.py check --fail-level WARNING

  gate "check --deploy (production settings)"
  # Swap in the server template for this one command, restoring whatever was there.
  LS="config/local_settings.py"
  BACKUP=""
  if [[ -f "$LS" ]]; then BACKUP="$(mktemp)"; cp "$LS" "$BACKUP"; fi
  restore() { if [[ -n "$BACKUP" ]]; then cp "$BACKUP" "$LS"; rm -f "$BACKUP"; else rm -f "$LS"; fi; }
  trap restore EXIT
  cp "$ROOT/$SERVER_SETTINGS" "$LS"
  run env DJANGO_SECRET_KEY="$DEPLOY_SECRET" POSTGRES_PASSWORD="$DEPLOY_DB_PASSWORD" \
    python manage.py check --deploy --fail-level WARNING
  restore
  trap - EXIT

  if [[ "$SKIP_TESTS" == "0" ]]; then
    export DJANGO_TEST_DB_NAME="$TEST_DB"
    if [[ "${COVERAGE:-0}" == "1" ]] && python -c "import coverage" 2>/dev/null; then
      gate "test under coverage (DB: $TEST_DB)"
      # shellcheck disable=SC2086
      run coverage run --source=apps manage.py test --noinput ${TEST_ARGS:-}
      coverage report --skip-empty | tail -1
      coverage xml -o coverage.xml >/dev/null 2>&1 || true
    else
      gate "test (DB: $TEST_DB)"
      # shellcheck disable=SC2086
      run python manage.py test --noinput ${TEST_ARGS:-}
    fi
  fi
fi

if (( ${#FAILED[@]} )); then
  printf '\n==> FAILED gates:\n'
  printf '   - %s\n' "${FAILED[@]}"
  exit 1
fi
step "backend checks passed"
