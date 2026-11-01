/**
 * Admin → Menu → item drawer, Price: One price | Sizes (catalog.md § Sizes on the item form).
 *
 * Sizes are saved with the item, as `variants` on `POST /catalog/items/` (`{name, price}` rows; no
 * base price, the server keeps the lowest size price) and `PATCH /catalog/items/<id>/` (the item's
 * whole size list: `{id, price}` keeps a size, `{name, price}` adds one, a size left out is removed).
 * Short name and recipe share stay in the Variants tab.
 */
import type { MenuItem } from "@/lib/admin/types";

export type PriceMode = "one" | "sizes";

/** One size row as typed. `id` = a size the item already has (its name is not changed here). */
export type SizeRow = { key: string; id?: string; name: string; price: string };

export type SizeSaveRow = { id: string; price: string } | { name: string; price: string };

/** The most sizes one item can have (server: ITEM_SIZES_MAX). */
export const ITEM_SIZES_MAX = 20;

/** Money as the server takes it: whole number with at most 2 decimal places. */
const PRICE_RE = /^\d{1,10}(\.\d{1,2})?$/;

let lastKey = 0;

export function newSizeRow(name = ""): SizeRow {
  lastKey += 1;
  return { key: `new-${lastKey}`, name, price: "" };
}

/** What Sizes starts with on an item that has none: Half and Full, prices to fill in. */
export function starterSizeRows(): SizeRow[] {
  return [newSizeRow("Half"), newSizeRow("Full")];
}

/** The item's sizes as rows, in the order the POS shows them. */
export function sizeRowsFrom(item: Pick<MenuItem, "variants">): SizeRow[] {
  return item.variants.map((v) => ({ key: v.id, id: v.id, name: v.name, price: v.price }));
}

/** First problem with the rows, in the shop's words, and which row; null = ready to save. */
export function sizeRowsProblem(rows: SizeRow[]): { message: string; key?: string; field?: "name" | "price" } | null {
  if (rows.length === 0) return { message: "Add at least one size, or pick One price." };
  if (rows.length > ITEM_SIZES_MAX) return { message: `An item can have up to ${ITEM_SIZES_MAX} sizes.` };
  const seen = new Set<string>();
  for (const row of rows) {
    const name = row.name.trim();
    if (!name) return { message: "Give every size a name.", key: row.key, field: "name" };
    const sameName = name.toLocaleLowerCase();
    if (seen.has(sameName)) {
      return { message: `“${name}” is there twice. Each size needs its own name.`, key: row.key, field: "name" };
    }
    seen.add(sameName);
    if (!PRICE_RE.test(row.price.trim())) {
      return { message: `Enter a price for ${name}, e.g. 120 or 120.50.`, key: row.key, field: "price" };
    }
  }
  return null;
}

/** The `variants` list to send: kept sizes by id, new ones by name. */
export function sizesSaveBody(rows: SizeRow[]): SizeSaveRow[] {
  return rows.map((r) =>
    r.id ? { id: r.id, price: r.price.trim() } : { name: r.name.trim(), price: r.price.trim() },
  );
}

/** Sizes the item has now that this save takes away (asked before saving). */
export function removedSizeNames(
  item: Pick<MenuItem, "variants"> | null,
  mode: PriceMode,
  rows: SizeRow[],
): string[] {
  if (!item) return [];
  const kept = new Set(mode === "sizes" ? rows.map((r) => r.id).filter(Boolean) : []);
  return item.variants.filter((v) => !kept.has(v.id)).map((v) => v.name);
}
