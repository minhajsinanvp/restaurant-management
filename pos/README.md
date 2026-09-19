# MeelMate POS — staff floor / take-order (Next.js)

Online-first PWA shell against `/api/v1`. Types: `docs/v2/types/pos.md`.

```bash
# API (repo root)
docker compose up -d
docker compose exec api python manage.py migrate
docker compose exec api python manage.py bootstrap_pos_demo

# POS
cd pos
cp .env.local.example .env.local
npm install
npm run dev
```

Open http://127.0.0.1:3000  

Login fields are empty — use your shop code / email / password  
(or after `bootstrap_pos_demo`: slug `democafe` · `owner@democafe.test` · `pass12345`).

Fresh DB / wipe: see repo root `README.md` → **Wipe everything**.
