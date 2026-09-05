#!/usr/bin/env bash
# One-shot fix for broken /login chunks on Tech-Lab. Run from /home/meelmate as root or serveraudit.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

echo "==> stop web"
pm2 stop meelmate-web 2>/dev/null || true

echo "==> pull (optional if already pulled)"
git pull --ff-only origin staging 2>/dev/null || git pull --ff-only 2>/dev/null || true

echo "==> verify build script (must NOT use --turbopack)"
grep '"build"' "$ROOT/web/package.json"

echo "==> clean + webpack build"
cd "$ROOT/web"
rm -rf .next
npm ci
npm run build

echo "==> prove bad turbopack hashes gone (should print MISSING)"
for f in eea04a2eb8af719d.js c429a96b31368238.css turbopack-201b798925b744d2.js; do
  if [[ -f ".next/static/chunks/$f" ]]; then echo "PRESENT $f"; else echo "MISSING $f"; fi
done

echo "==> restart web"
cd "$ROOT"
pm2 delete meelmate-web 2>/dev/null || true
pm2 start infra/ecosystem.config.cjs --only meelmate-web
pm2 save
sleep 2

echo "==> local chunk check (all must be 200)"
html=$(curl -s http://127.0.0.1:3000/login)
echo "$html" | grep -q 'Server staff' && echo "WARN: still old Server staff HTML" || echo "OK: no Server staff link"
echo "$html" | grep -oE '/_next/static/chunks/[^"]+\.(js|css)' | sort -u | while read -r p; do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:3000$p")
  echo "$code $p"
done

echo "==> done — hard refresh https://meelmate.in/login (private window)"
