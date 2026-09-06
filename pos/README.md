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

Demo: slug `democafe` · `owner@democafe.test` · `pass12345`
