"use client";

/**
 * The menu the POS screens share (quick-bill.md § Switching screens). Counter and a ticket used
 * to throw the menu away and ask for it again on every switch (items, categories, shop
 * settings, kitchen notes), so each tap on a strip chip showed "Loading menu…" first. The last
 * answer now outlives the page: a screen starts with it at once and asks again in the background
 * only when it is older than `MENU_FRESH_MS`. Another sign-in or branch never sees it.
 */
import { api } from "./api";
import { loadCache, saveCache } from "./offline/cache";
import { getSession } from "./session";
import type { CatalogCategory, KitchenNote, MenuItem } from "./types";

/** `GET /tenant/settings/` fields the POS screens read (any staff may read them). */
export type PosShopPrefs = {
  name?: string;
  currency_code?: string;
  tax_regime?: string;
  prices_include_tax?: boolean;
  packing_charge_enabled?: boolean;
  waiters_can_bill?: boolean;
  /** Manager PIN switch (manager-approval.md § Shop setting): the Edit items PIN box. */
  manager_pin_required?: boolean;
};

export type MenuBundle = {
  /** Sign-in and branch the menu belongs to. */
  key: string;
  items: MenuItem[];
  /** In admin order (`sort_order`); [] when the call failed. */
  categories: CatalogCategory[];
  /** null: the call failed — the page keeps what it had. */
  prefs: PosShopPrefs | null;
  /** Kitchen-note presets; the device cache's when the API had none (older API, hiccup). */
  notes: KitchenNote[] | null;
  at: number;
};

/** A menu younger than this is not asked for again when the cashier switches screens. */
export const MENU_FRESH_MS = 60_000;

let snapshot: MenuBundle | null = null;
let inflight: { key: string; promise: Promise<MenuBundle> } | null = null;

function sessionKey(): string {
  const s = getSession();
  return s.token ? `${s.slug || ""}:${s.token}:${s.branchId || ""}` : "";
}

/** The kept menu of this sign-in, or null (none yet, or another sign-in's). */
export function menuSnapshot(): MenuBundle | null {
  const key = sessionKey();
  return key && snapshot?.key === key ? snapshot : null;
}

/**
 * Ask the server for the menu and keep it (also in the device cache, for offline). Rejects
 * when the items call fails, so the page can fall back to the device cache as before. Two
 * screens asking at once share one round of calls.
 */
export function fetchMenuBundle(): Promise<MenuBundle> {
  const key = sessionKey();
  if (inflight?.key === key) return inflight.promise;
  const promise = Promise.all([
    api<MenuItem[]>("/catalog/items/"),
    api<CatalogCategory[]>("/catalog/categories/").catch(() => [] as CatalogCategory[]),
    api<PosShopPrefs>("/tenant/settings/").catch(() => null),
    // Older API (404) or a hiccup → the device cache's presets below.
    api<KitchenNote[]>("/catalog/kitchen-notes/").catch(() => null),
  ])
    .then(async ([items, cats, prefs, notes]) => {
      const presets = Array.isArray(notes) ? notes : undefined;
      // The device cache is for offline only: a broken one (private window) never fails the menu.
      const cached = await loadCache().catch(() => null);
      const bundle: MenuBundle = {
        key,
        items: items.filter(Boolean),
        categories: [...cats].sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0)),
        prefs,
        notes: presets ?? cached?.kitchen_notes ?? null,
        at: Date.now(),
      };
      await saveCache(bundle.items, cached?.floor || [], presets).catch(() => undefined);
      if (sessionKey() === key) snapshot = bundle;
      return bundle;
    })
    .finally(() => {
      if (inflight?.promise === promise) inflight = null;
    });
  inflight = { key, promise };
  return promise;
}

export function isMenuFresh(bundle: MenuBundle): boolean {
  return Date.now() - bundle.at < MENU_FRESH_MS;
}

/** The kept menu while it is fresh, else a new fetch (`fetchMenuBundle`). */
export function getMenuBundle(): Promise<MenuBundle> {
  const kept = menuSnapshot();
  if (kept && isMenuFresh(kept)) return Promise.resolve(kept);
  return fetchMenuBundle();
}

/** Test hook. */
export function resetMenuStore(): void {
  snapshot = null;
  inflight = null;
}
