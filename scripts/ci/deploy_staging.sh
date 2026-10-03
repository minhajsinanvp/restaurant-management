#!/usr/bin/env bash
# Run ON the MeelMate droplet (GitLab shell runner tag: meelmate).
# Syncs /home/meelmate/code to origin/staging and rebuilds api + web.
set -euo pipefail

DEPLOY_DIR="${DEPLOY_DIR:-/home/meelmate/code}"
BRANCH="${DEPLOY_BRANCH:-staging}"

if [[ ! -d "${DEPLOY_DIR}/.git" ]]; then
  echo "ERROR: ${DEPLOY_DIR} is not a git checkout."
  exit 1
fi

cd "${DEPLOY_DIR}"

echo "==> fetch ${BRANCH}"
git fetch --prune origin
git checkout "${BRANCH}"
git reset --hard "origin/${BRANCH}"

export NEXT_PUBLIC_API_BASE="${NEXT_PUBLIC_API_BASE:-https://api.meelmate.in/api/v1}"
export NEXT_PUBLIC_TENANT_BASE_DOMAIN="${NEXT_PUBLIC_TENANT_BASE_DOMAIN:-meelmate.in}"
export SKIP_PULL=1

echo "==> restart stack (api + web + caddy)"
./server_restart.sh

echo "==> smoke"
curl -sS -o /dev/null -w "api health HTTP %{http_code}\n" -I https://api.meelmate.in/health/ || \
  curl -sS -o /dev/null -w "local health HTTP %{http_code}\n" -I http://127.0.0.1:8000/health/ || true

echo "==> deploy done @ $(git rev-parse --short HEAD)"
