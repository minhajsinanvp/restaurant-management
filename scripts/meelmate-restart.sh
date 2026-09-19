#!/usr/bin/env bash
# MeelMate production restart helpers — run ON the droplet (ssh meelmate).
#
# Usage:
#   ./meelmate-restart.sh api|backend     # Docker API only
#   ./meelmate-restart.sh docker          # All compose services (api+db+redis)
#   ./meelmate-restart.sh frontends       # POS / Admin / KDS systemd
#   ./meelmate-restart.sh caddy           # Reload reverse proxy
#   ./meelmate-restart.sh full            # API + frontends + caddy
#   ./meelmate-restart.sh deploy          # git pull + rebuild + migrate + restart
#
# Optional:
#   MEELMATE_CODE=/path/to/repo ./meelmate-restart.sh api
#   MEELMATE_BRANCH=staging ./meelmate-restart.sh deploy

set -euo pipefail

resolve_code_dir() {
  if [[ -n "${MEELMATE_CODE:-}" ]]; then
    echo "${MEELMATE_CODE}"
    return
  fi
  for candidate in /home/meelmate/code /opt/meelmate; do
    if [[ -f "${candidate}/docker-compose.yml" ]]; then
      echo "${candidate}"
      return
    fi
  done
  # Local clone fallback (dev machine)
  local here
  here="$(cd "$(dirname "$0")/.." && pwd)"
  if [[ -f "${here}/docker-compose.yml" ]]; then
    echo "${here}"
    return
  fi
  echo "ERROR: docker-compose.yml not found. Set MEELMATE_CODE=/path/to/repo" >&2
  exit 1
}

CODE_DIR=""
BRANCH="${MEELMATE_BRANCH:-staging}"
HEALTH_URL="${MEELMATE_HEALTH_URL:-https://api.meelmate.in/health/}"

ensure_code_dir() {
  if [[ -z "${CODE_DIR}" ]]; then
    CODE_DIR="$(resolve_code_dir)"
  fi
}

cd_code() {
  ensure_code_dir
  cd "${CODE_DIR}"
  echo "==> code: ${CODE_DIR}"
}

health_check() {
  echo "==> health: ${HEALTH_URL}"
  curl -sS -o /dev/null -w "HTTP %{http_code}\n" -I "${HEALTH_URL}" || true
}

cmd_api() {
  cd_code
  echo "==> docker compose restart api"
  docker compose restart api
  docker compose ps
  health_check
}

cmd_docker() {
  cd_code
  echo "==> docker compose restart (all)"
  docker compose restart
  docker compose ps
  health_check
}

cmd_frontends() {
  echo "==> systemctl restart meelmate-pos meelmate-admin meelmate-kds"
  sudo systemctl restart meelmate-pos meelmate-admin meelmate-kds
  sudo systemctl status meelmate-pos meelmate-admin meelmate-kds --no-pager || true
}

cmd_caddy() {
  echo "==> systemctl reload caddy"
  sudo systemctl reload caddy
  health_check
}

cmd_full() {
  cd_code
  echo "==> full restart: api + frontends + caddy"
  docker compose restart api
  sudo systemctl restart meelmate-pos meelmate-admin meelmate-kds
  sudo systemctl reload caddy
  docker compose ps
  sudo systemctl status meelmate-pos meelmate-admin meelmate-kds --no-pager || true
  health_check
}

cmd_deploy() {
  cd_code
  echo "==> deploy: pull (${BRANCH}) + build + migrate + api restart"
  git pull --ff-only "origin" "${BRANCH}"
  docker compose build api
  docker compose up -d
  docker compose exec -T api pip install -r requirements.txt
  docker compose exec -T api python manage.py collectstatic --noinput
  docker compose exec -T api python manage.py migrate
  docker compose restart api
  docker compose ps
  health_check
}

usage() {
  cat <<EOF
MeelMate server restart

  api|backend   Restart Docker API only
  docker        Restart all Docker Compose services
  frontends     Restart POS / Admin / KDS
  caddy         Reload Caddy
  full          API + frontends + Caddy
  deploy        git pull + rebuild + migrate + API restart

Env:
  MEELMATE_CODE=/home/meelmate/code
  MEELMATE_BRANCH=staging
  MEELMATE_HEALTH_URL=https://api.meelmate.in/health/

From laptop:
  ssh meelmate 'bash -s' < scripts/meelmate-restart.sh api
  # or copy scripts/ to server and run there
EOF
}

main() {
  local mode="${1:-}"
  case "${mode}" in
    api|backend) cmd_api ;;
    docker) cmd_docker ;;
    frontends|fe) cmd_frontends ;;
    caddy) cmd_caddy ;;
    full) cmd_full ;;
    deploy|pull) cmd_deploy ;;
    -h|--help|help|"") usage; [[ -n "${mode}" ]] || exit 1 ;;
    *)
      echo "Unknown mode: ${mode}" >&2
      usage
      exit 1
      ;;
  esac
}

main "$@"
