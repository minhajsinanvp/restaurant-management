#!/usr/bin/env bash
# Pull latest code and restart MeelMate API + web (run on the server from repo root).
# Usage: ./restart.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

echo "==> git pull"
git pull --ff-only

echo "==> backend deps + migrate"
cd "$ROOT/backend"
# shellcheck disable=SC1091
source .venv/bin/activate
pip install -q -r requirements.txt
python manage.py migrate --noinput
python manage.py collectstatic --noinput 2>/dev/null || true

echo "==> web install + build"
cd "$ROOT/web"
if [[ -f package-lock.json ]]; then
  npm ci
else
  npm install
fi
npm run build

echo "==> pm2 reload"
cd "$ROOT"
if command -v pm2 >/dev/null 2>&1; then
  if pm2 describe ordermate-api >/dev/null 2>&1; then
    pm2 reload infra/ecosystem.config.cjs --update-env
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
