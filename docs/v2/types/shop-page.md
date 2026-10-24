# Shop public page (`{slug}.meelmate.in/`) — MeelMate ERP V2

A shop's own landing page: name, tagline, hours, address, map, Instagram and a view-only menu
from the live catalog. It is off by default. When it is off (or the shop is suspended),
`{slug}.meelmate.in/` still opens staff login as before.

Code: `backend/apps/core/shop_page.py` (clean + payload), `public_views.py` (endpoint);
UI `web/src/app/shop/` (rendered at `/` on a shop subdomain through `web/src/middleware.ts`),
editor in Admin → Shop profile → **Public page**.

## Tenant field

`Tenant.public_page` is a JSON object with `db_default` `{}`. Every key is optional; the API
always returns all keys with their defaults filled in.

```
enabled: bool        # default false. Page shown only when true
tagline: string      # ≤ 120, e.g. "Tasty bites & fresh brews"
about: string        # ≤ 600, plain text, newlines kept
hours: string        # ≤ 80, display text, e.g. "Every day · 4 pm – 12 am"
instagram: string    # handle without "@" or URL, stored as the handle: [A-Za-z0-9._]{1,30}
maps_url: string     # ≤ 500, must start with https://
show_prices: bool    # default true. false = menu without prices
accent: string       # "#RRGGBB" brand colour, "" = default theme
```

## Public endpoint

`GET /api/v1/public/shop-page/`. No login (`PUBLIC_ENDPOINTS`, URL name `public-shop-page`).
The shop comes from the host subdomain or `X-Tenant-Slug`, as on every other route.
Per-IP throttle scope `shop_page` (default `600/min`). The caller is normally the web server,
one IP for every shop, so the budget is shared. `Cache-Control: public, max-age=60`.

- No shop resolved → 404 `not_found`.
- Page off, or shop `suspended` → 404 `page_not_published`. Trial, active and expired shops are shown.

200 `data`:
```
{
  slug, name, tagline, about, hours,
  instagram_handle: string | null,
  instagram_url: string | null,     # https://www.instagram.com/<handle>/
  maps_url: string | null,
  phone: string,                    # Tenant.phone ("" when not set)
  address_lines: string[],          # address_line1, address_line2, "city - pincode" (non-empty only)
  fssai_license: string,            # "" when not set
  currency_code: string,            # format prices with this; never assume ₹
  accent: string | null,
  show_prices: bool,
  categories: [{
    slug, name,
    items: [{
      slug, name, description,
      is_veg: bool | null,
      price: string | null,         # base_price "90.00"; null when show_prices=false
      variants: [{ name, price: string | null }],   # active only, by sort_order
      image_url: string | null      # absolute media URL
    }]
  }]
}
```
Only active categories with at least one active item are listed, in `sort_order` then name.
Items follow the same order. No internal ids, GSTIN, tax or cost data are exposed.

## Settings API (owner / manager)

`GET /api/v1/tenant/settings/` also returns `public_page` (full object, defaults filled).

`PATCH /api/v1/tenant/settings/` with `{ "public_page": { ...any subset... } }` merges the keys
into the stored object. A 400 `validation_error` returns `details` keyed
`public_page.<key>`, e.g. `{ "public_page.instagram": "Instagram handle: letters, numbers, . and _ only" }`.
Unknown keys are rejected. Changes are audited as `tenant.public_page.update` with from/to per key.

## Web

- `web/src/middleware.ts`: on a shop subdomain, `/` is **rewritten** (URL stays `/`) to `/shop`.
- `/shop` is a server component. It fetches the endpoint with `X-Tenant-Slug` and caches
  the parsed result per shop for 60 s with `unstable_cache`. The cached result is either the page
  or "off" (404). It doesn't use `fetch`'s `revalidate`, because Next caches only 200s, so a page
  switched off would stay public. Other API errors are not cached: the last good copy keeps
  showing, and on a cold cache a shop host goes to `/admin/login`. On, off and edits take effect
  within about a minute.
- API base: `API_INTERNAL_BASE` (server-only env) when set, else `NEXT_PUBLIC_API_BASE` if it is
  absolute. Production uses the public `https://api.meelmate.in/api/v1`. Local Docker needs
  `API_INTERNAL_BASE=http://api:8000/api/v1`, plus that host in the API's allowed hosts.
- On hosts that are not a shop (localhost, apex), `/shop?slug=<code>` previews a shop. Previews
  are `noindex`. On the shop host the canonical URL is `https://<slug>.meelmate.in/`, with
  Restaurant JSON-LD.
- The footer always links **Staff login** (`/admin/login`).
- Admin → Shop profile → **Public page**: the publish switch saves when clicked; the content
  fields save with their own button.

## Seed packs

`python manage.py seed_shop_pack <pack> --slug <shop>` loads a client's menu and public page
from `backend/apps/core/shop_packs/<pack>.py`. It is idempotent, upserting by slug.
- It soft-clears the Kerala demo pack first (menu, categories, stock, recipes, supplier, and the
  demo staff with the known password), but keeps tables. `--keep-demo` skips this.
- The public page and the blank address/profile fields are filled only when empty.
  `--overwrite-page` replaces the page.
- `--dry-run` prints what would change and rolls back.

Packs: `nutmug` (Nut.Mug, Valamboor). The menu (75 items, 13 categories) and prices come from
the shop's printed menu card (2026-10-18). The page text, hours and map come from its Instagram and
Google Maps. Items the card lists without a price are left out; see the pack docstring.

`mazak` (Mazak Arabic Restaurant, Kalankavu): enquiry pack, 16 items in 5 categories (Mandhi,
Madhooth, Alfaham, Extras, Drinks) with Quarter / Half / Full portions. There is no menu card yet, so
the prices are estimates. The page ships switched off with prices hidden. It has no kitchen notes
because the shop bills at the counter only (counter preset).
