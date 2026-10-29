"use client";

/**
 * Top sellers chip (quick-bill.md § Short codes and top sellers) for Counter and a ticket alike:
 * the most-sold items of the last 30 days, best first (`GET /catalog/items/top/`). Kept in
 * memory across screens (asked again after `TOP_FRESH_MS`) and on the device for offline.
 */
import { useEffect, useMemo, useState } from "react";

import { api } from "./api";
import { menuSnapshot } from "./menuStore";
import { getSession } from "./session";
import type { MenuItem } from "./types";

/** The "Top sellers" chip's value (a real category could be called "top"). */
export const TOP_SELLERS = "__top_sellers";
/** A screen opens on Top sellers when it has at least this many items (quick-bill.md). */
export const TOP_SELLERS_MIN = 4;
/** Thirty days of sales barely move in a few minutes. */
export const TOP_FRESH_MS = 5 * 60_000;
/** Last top-sellers list, so the chip still works offline. */
const TOP_CACHE_KEY = "meelmate.pos.top_sellers";

let kept: { key: string; ids: string[]; at: number } | null = null;

function sessionKey(): string {
  const s = getSession();
  return s.token ? `${s.slug || ""}:${s.token}:${s.branchId || ""}` : "";
}

function keptIds(): string[] | null {
  const key = sessionKey();
  return key && kept?.key === key ? kept.ids : null;
}

export function readTopCache(): string[] {
  try {
    const raw = window.localStorage.getItem(TOP_CACHE_KEY);
    const ids = raw ? (JSON.parse(raw) as unknown) : null;
    return Array.isArray(ids) ? ids.filter((v): v is string => typeof v === "string") : [];
  } catch {
    return [];
  }
}

function writeTopCache(ids: string[]) {
  try {
    window.localStorage.setItem(TOP_CACHE_KEY, JSON.stringify(ids));
  } catch {
    /* per-device convenience only */
  }
}

/** Top sellers still on `menu`, best first. */
export function topSellerItems<T extends Pick<MenuItem, "id">>(menu: readonly T[], ids: readonly string[]): T[] {
  const byId = new Map(menu.map((m) => [m.id, m]));
  return ids.map((id) => byId.get(id)).filter((m): m is T => Boolean(m));
}

/**
 * The chip a screen opens on: Top sellers when the kept menu already has enough of them, so a
 * switch never flashes the All list first. "all" on a first load (the page switches once the
 * list arrives, unless the cashier picked a chip).
 */
export function openingCategory(): string {
  const items = menuSnapshot()?.items;
  const ids = keptIds();
  if (!items || !ids) return "all";
  return topSellerItems(items, ids).length >= TOP_SELLERS_MIN ? TOP_SELLERS : "all";
}

export function useTopSellers(menu: readonly MenuItem[], enabled: boolean) {
  const [ids, setIds] = useState<string[]>(() => keptIds() ?? []);

  useEffect(() => {
    if (!enabled) return;
    const key = sessionKey();
    const known = kept?.key === key ? kept : null;
    if (known) setIds(known.ids);
    if (known && Date.now() - known.at < TOP_FRESH_MS) return;
    let live = true;
    api<{ menu_item_id: string; quantity: string }[]>("/catalog/items/top/")
      .then((rows) => {
        const next = rows.map((r) => r.menu_item_id);
        if (sessionKey() === key) kept = { key, ids: next, at: Date.now() };
        writeTopCache(next);
        if (live) setIds(next);
      })
      .catch(() => {
        // Optional (older API, offline): the device's last list.
        if (live) setIds((prev) => (prev.length ? prev : readTopCache()));
      });
    return () => {
      live = false;
    };
  }, [enabled]);

  const topItems = useMemo(() => topSellerItems(menu, ids), [menu, ids]);
  const topRank = useMemo(() => new Map(topItems.map((m, i) => [m.id, i])), [topItems]);
  return { topItems, topRank, showTopChip: topItems.length >= TOP_SELLERS_MIN };
}

/** Test hook. */
export function resetTopSellers(): void {
  kept = null;
}
