#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "==> Starting Postgres (docker compose)"
docker compose -f infra/docker-compose.yml up -d postgres

echo "==> Backend setup"
cd backend
python3.12 -m venv .venv 2>/dev/null || true
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo

echo "==> Web setup"
cd "$ROOT/web"
npm install
cp -n .env.example .env.local 2>/dev/null || true

echo ""
echo "Done. Run in separate terminals:"
echo "  Backend:  cd backend && source .venv/bin/activate && python manage.py runserver 8000"
echo "  Web:      cd web && npm run dev"
echo "  Mobile:   cd mobile && npm start && npm run android"
echo ""
echo "Log in with accounts created by your seed/admin — credentials are not printed here."
echo ""
echo "Login: ask admin (tenant code from restaurant setup)"
echo "Staff: ask admin (PIN from staff setup)"
