import type { FloorRow, MenuItem } from "@/lib/pos/types";

import { offlineDb } from "./db";

export async function saveCache(menu_items: MenuItem[], floor: FloorRow[]) {
  await offlineDb.cache.put({
    id: "pos",
    menu_items,
    floor,
    cached_at: new Date().toISOString(),
  });
}

export async function loadCache(): Promise<{
  menu_items: MenuItem[];
  floor: FloorRow[];
  cached_at: string | null;
} | null> {
  const row = await offlineDb.cache.get("pos");
  if (!row) return null;
  return {
    menu_items: row.menu_items,
    floor: row.floor,
    cached_at: row.cached_at,
  };
}
