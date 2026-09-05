#!/usr/bin/env bash
# Rebuild and restart MeelMate via systemd (Tech-Lab). Run as root after git pull.
# Usage: sudo ./restart.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run as root: sudo $0"
  exit 1
fi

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

echo "==> stop stray PM2 copies (systemd owns prod)"
if command -v pm2 >/dev/null 2>&1; then
  pm2 delete meelmate-api meelmate-web ordermate-api ordermate-web 2>/dev/null || true
fi
# Kill orphans that hold :8000 / :3000 outside systemd
fuser -k 8000/tcp 2>/dev/null || true
fuser -k 3000/tcp 2>/dev/null || true
sleep 1

echo "==> systemd restart"
systemctl restart meelmate-api
systemctl restart meelmate-web
sleep 2
systemctl --no-pager --full status meelmate-api meelmate-web || true

echo "==> smoke"
curl -s -o /dev/null -w "api:%{http_code}\n" -H "Host: meelmate.in" http://127.0.0.1:8000/api/
curl -s -o /dev/null -w "web:%{http_code}\n" http://127.0.0.1:3000/login

echo "==> done"
