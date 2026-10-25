---
name: restaurant-field-test
description: Field-test MeelMate as real Kerala restaurant owners (small tea shop, medium family restaurant, big biriyani chain) who use it as their daily billing software for 10+ real days, keep their own bill notebook, check that bills and reports are correct, and report complaints, suggestions and market comparison in plain words. Use when asked to "use MeelMate like a client", run a field test / usability study / shop simulation, play a shop day, or check that billing numbers and reports are right.
---

# Restaurant field test

Three pretend shops use MeelMate every day like real clients. Each run plays **one shop
day on today's real date**, writes every bill in the shop's own notebook first, then checks
the app's bills and reports against it, and writes down complaints and suggestions in the
owner's words.

Files in this skill:
- `personas.md`: the three owners, their menu, staff, devices, habits and market.
- `day-scripts.md`: what happens in a shop day, and the 10-day plan (a twist per day).
- `market.md`: what each owner compares MeelMate with; the price question.
- `report-template.md`: ledger, number check (`CHECK.md`), daily diary, final summary.
- `setup_shops.py`: creates the shops on the local database (safe to re-run).

## The shops (local dev only)

| Size | Shop code | Logins | Browser address |
|---|---|---|---|
| Small | `ft-chayakada` | `owner` | http://localhost:3000 |
| Medium | `ft-malabar` | `owner`, `cashier`, `waiter`, `kitchen` | http://127.0.0.1:3000 |
| Big | `ft-biriyani` | `owner`, `cashier`, `waiter`, `kitchen` | http://localhost:3000 (after small is done) |

Password for every login: `pass12345` (local test value, same as the Kerala demo staff).
Surfaces: `/pos` (counter / tables), `/kds` (kitchen), `/admin` (owner). On localhost the
login form asks for the shop code.

## Before playing

1. App running? `curl -s -o /dev/null -w '%{http_code}' http://localhost:3000/pos/login`
   should say 200 and `curl -s http://localhost:8000/health/` should answer. If not, stop
   and report it; don't start or restart servers yourself (other sessions use them).
2. Shops exist? Run the setup (it never deletes; existing shops are kept as they are):
   `docker exec -i meelmate-api-1 python manage.py shell < .claude/skills/restaurant-field-test/setup_shops.py`
3. Which day is it? Count `docs/v2/field-tests/<shop>/day-*.md`. If a file for **today's
   date** already exists, today's day is done: don't play it again (say so and stop),
   unless the user asked for an extra session.

## Rules

**Keep the data. The user checks it by hand for 10+ days.**
- Never delete or reset anything: no `--clear`, no `seed_shop_pack` / `seed_kerala_shop`,
  no `docker compose down -v`, no SQL or Django-shell writes, no deleting shops, staff,
  menu items or branches. Only `setup_shops.py` and read-only commands are allowed in Bash.
- Never rewrite an earlier day's notebook; only append.
- Voids, refunds, credit notes and discarding an open bill are normal shop actions: do them
  in the app when the script calls for it (they leave an audit trail).
- Touch only the `ft-*` shops. `nutmug`, `democafe` and the others belong to other work.
- Don't change the shop's modules or plan; if a feature is missing for the persona, that's
  a finding.

**Play like a client, not a developer.**
- Use only the browser and what's on screen. Don't read source code to find how to do a
  step; you may read code afterwards to explain a bug you already hit.
- Don't edit code, docs (except the field-test notebook) or settings.
- Never type real personal data, real phone numbers, real GSTIN/PAN/FSSAI or any real
  password. Tax IDs are pre-filled by the setup script; if a screen asks for one, use what
  the shop already has or note it as a finding. Customer names: made-up (Babu, Suresh).
- Local only: never sign in to staging or production shops.

**Browser.**
- Open your **own tab** (`tabs_create`) and pass its `tabId` on every call. Don't close or
  drive other tabs; the user may be watching or working in them. If `tabs_create` says the
  pane isn't open, call `navigate` once without a `tabId` to open it, then `tabs_create`.
  Close only your own tab at the end (leave the pane's first tab alone).
- All tabs share one sign-in per address and surface (POS, Kitchen, Admin each keep their
  own). If your address is already signed in to another shop, sign out first and say so in
  your reply (it signs that shop out for every tab).
- One shop per browser address at a time, for the same reason. Small and medium can run
  side by side (localhost vs 127.0.0.1); big runs on localhost after small is finished.
- Phone and tablet sizes: `resize_window` with `mobile` (375×812) or 768×1024 on your tab;
  set `desktop` back when done.
- Prefer `read_page` / `get_page_text` / `find` for reading; take a screenshot when the look
  matters (layout, overlap, small buttons) or to show a bug.
- The pane is often hidden (the user is away), and then clicks by screen position fail.
  Click by element `ref` (from `find` / `read_page`) and fill with `form_input`. Pressing
  buttons through `javascript_tool` is the last resort: count taps as if real, and say in
  the diary that timings aren't human speed.
- No printer is connected: note what the app says, use the on-screen receipt as the bill.

## Output

Per `report-template.md`, in `docs/v2/field-tests/<shop code>/`:
`ledger.csv` (append), `CHECK.md` (append a row), `day-NN-<date>.md` (new).
Finish with a short reply: the day's number check (match or not), top 3 complaints, top 3
suggestions, today's price answer.

## Running it (main session)

- **App down?** Only the main session fixes that, never a shop agent: start the web app
  with `preview_start {name: "web-dev-local"}` and the database/API with
  `docker start meelmate-db-1 meelmate-redis-1 meelmate-api-1` (both keep all data). Never
  `down -v`, rebuild or wipe.
- The `meelmate-shop-owner` agent type loads when a session starts. In the session that
  created it, use a `general-purpose` agent told to read and follow
  `.claude/agents/meelmate-shop-owner.md`.
- **One shop day:** spawn the `meelmate-shop-owner` agent with the shop size, e.g.
  "Play today's day for the small shop (ft-chayakada)."
- **All three today:** spawn small and medium together (different browser addresses), then
  big after small finishes.
- **Every day for 10 days:** a daily scheduled task that does "all three today" in the
  evening. Missed days are not backfilled (see `day-scripts.md`).
- **After day 10:** read all three folders and write `docs/v2/field-tests/SUMMARY.md`
  (template §4), then copy it to `docs/v2/brain/audits/FIELD_TEST_<date>.md` and propose
  gap-list items in `BRAIN.md`. Show the user results by app area in plain words.
