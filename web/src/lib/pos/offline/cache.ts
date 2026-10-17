import type { FloorRow, KitchenNote, MenuItem } from "@/lib/pos/types";

import { offlineDb } from "./db";

/**
 * Cache the menu + floor for offline use. Kitchen-note presets ride along with the menu
 * (kitchen-notes.md § POS UI); a caller that doesn't fetch them (the floor) keeps the ones
 * already cached.
 */
export async function saveCache(menu_items: MenuItem[], floor: FloorRow[], kitchen_notes?: KitchenNote[]) {
  const keep = kitchen_notes === undefined ? (await offlineDb.cache.get("pos"))?.kitchen_notes : kitchen_notes;
  await offlineDb.cache.put({
    id: "pos",
    menu_items,
    floor,
    ...(keep ? { kitchen_notes: keep } : {}),
    cached_at: new Date().toISOString(),
  });
}

export async function loadCache(): Promise<{
  menu_items: MenuItem[];
  floor: FloorRow[];
  /** null = never cached (older API or not fetched yet). */
  kitchen_notes: KitchenNote[] | null;
  cached_at: string | null;
} | null> {
  const row = await offlineDb.cache.get("pos");
  if (!row) return null;
  return {
    menu_items: row.menu_items,
    floor: row.floor,
    kitchen_notes: Array.isArray(row.kitchen_notes) ? row.kitchen_notes : null,
    cached_at: row.cached_at,
  };
}
