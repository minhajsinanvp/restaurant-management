#!/usr/bin/env bash
# Rebuild and restart MeelMate API + web (run on the server from repo root after git pull).
# Usage: ./restart.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

echo "==> backend deps + migrate"
cd "$ROOT/backend"
# shellcheck disable=SC1091
source .venv/bin/activate
pip install -q -r requirements.txt
python manage.py migrate --noinput
python manage.py collectstatic --noinput 2>/dev/null || true

echo "==> web clean build"
cd "$ROOT/web"
if [[ -f package-lock.json ]]; then
  npm ci
else
  npm install
fi
rm -rf .next
npm run build

echo "==> pm2 restart (meelmate-api / meelmate-web)"
cd "$ROOT"
if command -v pm2 >/dev/null 2>&1; then
  # Drop old OrderMate process names if still running
  pm2 delete ordermate-api 2>/dev/null || true
  pm2 delete ordermate-web 2>/dev/null || true

  if pm2 describe meelmate-api >/dev/null 2>&1; then
    pm2 restart infra/ecosystem.config.cjs --update-env
  else
    pm2 start infra/ecosystem.config.cjs
  fi
  pm2 save
  pm2 status
else
  echo "pm2 not found — start API/web manually (see infra/ecosystem.config.cjs)"
  exit 1
fi

echo "==> done"
