/**
 * Production › Recipes helpers (docs/v2/types/production-vs-sales.md § 1. Setup).
 * Pure functions: the screen's live plate cost uses the same rules as the server
 * (apps/production/costing.py): cost per usable unit = unit cost ÷ (usable % / 100); a size
 * uses its own rows when it has any, else the main rows × its share; other cost × share.
 */
import type { StockItem } from "./types";

export type MakeMode = "piece" | "pot";

export type ProductionSize = {
  variant_id: string | null;
  name: string;
  price: string | null;
  recipe_share: string | null;
  own_recipe: boolean;
  cost_min: string | null;
  cost_normal: string | null;
  cost_max: string | null;
  cost_pct: string | null;
  missing_costs: string[];
};

export type ProductionLine = {
  id: string;
  variant_id: string | null;
  stock_item_id: string;
  stock_item_name: string;
  unit: string;
  cost_per_unit: string | null;
  usable_pct: string;
  usable_cost: string | null;
  is_active: boolean;
  qty_min: string;
  qty_normal: string;
  qty_max: string;
};

export type ProductionDishSummary = {
  menu_item_id: string;
  name: string;
  category: string;
  currency_code: string;
  make_mode: MakeMode;
  has_recipe: boolean;
  line_count: number;
  sizes: ProductionSize[];
};

export type ProductionDishDetail = {
  menu_item_id: string;
  name: string;
  currency_code: string;
  make_mode: MakeMode;
  extra_cost_per_sale: string;
  has_recipe: boolean;
  sizes: ProductionSize[];
  lines: ProductionLine[];
};

/** One editable row; `low` / `high` blank = same as normal. */
export type RecipeRowDraft = {
  key: string;
  stockItemId: string;
  low: string;
  normal: string;
  high: string;
};

export const MAX_LINES = 80;
export const QTY_MIN = 0.001;
export const QTY_MAX = 99999;

let rowSeq = 0;
export function newRowKey(): string {
  rowSeq += 1;
  return `r${rowSeq}`;
}

export function emptyRow(stockItemId = ""): RecipeRowDraft {
  return { key: newRowKey(), stockItemId, low: "", normal: "", high: "" };
}

function num(value: string | null | undefined): number | null {
  if (value == null) return null;
  const t = String(value).trim();
  if (t === "") return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
}

export function validQty(value: string): boolean {
  const n = num(value);
  return n !== null && n >= QTY_MIN && n <= QTY_MAX;
}

/** ₹ for one usable unit, or null when the stock item has no unit cost. */
export function usableCost(costPerUnit: string | null | undefined, usablePct: string | null | undefined): number | null {
  const cost = num(costPerUnit ?? null);
  if (cost === null) return null;
  const pct = num(usablePct ?? null) ?? 100;
  if (pct <= 0) return null;
  return (cost * 100) / pct;
}

export type StockCostInfo = { name: string; unit: string; usableCost: number | null; isActive: boolean };

export function stockInfoMap(stock: StockItem[], lines: ProductionLine[] = []): Map<string, StockCostInfo> {
  const map = new Map<string, StockCostInfo>();
  for (const s of stock) {
    map.set(s.id, {
      name: s.name,
      unit: s.unit,
      usableCost: usableCost(s.cost_per_unit, s.usable_pct ?? "100"),
      isActive: s.is_active,
    });
  }
  // Removed stock still in a recipe (not in the active stock list).
  for (const ln of lines) {
    if (!map.has(ln.stock_item_id)) {
      map.set(ln.stock_item_id, {
        name: ln.stock_item_name,
        unit: ln.unit,
        usableCost: usableCost(ln.cost_per_unit, ln.usable_pct),
        isActive: ln.is_active,
      });
    }
  }
  return map;
}

export type PlateCost = { min: number; normal: number; max: number; missing: string[]; rows: number };

function round2(n: number): number {
  return Math.round((n + Number.EPSILON) * 100) / 100;
}

/**
 * One plate of a size: `rows` (its own, or the main rows) × `share` + `extra` × `extraShare`.
 * Rows still being typed (no ingredient or no valid normal amount) are skipped.
 */
export function plateCost(
  rows: RecipeRowDraft[],
  stock: Map<string, StockCostInfo>,
  share: number,
  extra: number,
  extraShare: number,
): PlateCost {
  let min = 0;
  let normal = 0;
  let max = 0;
  let counted = 0;
  const missing: string[] = [];
  for (const r of rows) {
    const info = stock.get(r.stockItemId);
    if (!info || !validQty(r.normal)) continue;
    counted += 1;
    if (info.usableCost === null) {
      if (!missing.includes(info.name)) missing.push(info.name);
      continue;
    }
    const n = Number(r.normal);
    const lo = validQty(r.low) ? Number(r.low) : n;
    const hi = validQty(r.high) ? Number(r.high) : n;
    min += lo * info.usableCost * share;
    normal += n * info.usableCost * share;
    max += hi * info.usableCost * share;
  }
  const e = extra * extraShare;
  return { min: round2(min + e), normal: round2(normal + e), max: round2(max + e), missing, rows: counted };
}

/** Food cost as % of the price, 1 place; null without a price. */
export function costPct(cost: number, price: string | null | undefined): number | null {
  const p = num(price ?? null);
  if (!p) return null;
  return Math.round((cost / p) * 1000) / 10;
}

/** First problem in a set of rows, in the owner's words, or null. */
export function rowsError(rows: RecipeRowDraft[], stock: Map<string, StockCostInfo>, sizeLabel: string): string | null {
  const seen = new Set<string>();
  for (const r of rows) {
    const name = stock.get(r.stockItemId)?.name ?? "an ingredient";
    if (!r.stockItemId) return `${sizeLabel}: choose an ingredient on every row, or remove the empty row.`;
    if (seen.has(r.stockItemId)) return `${sizeLabel}: ${name} is in the recipe twice.`;
    seen.add(r.stockItemId);
    if (!validQty(r.normal)) return `${sizeLabel}: enter the normal amount of ${name}.`;
    if (r.low.trim() && !validQty(r.low)) return `${sizeLabel}: the lowest amount of ${name} is not a number.`;
    if (r.high.trim() && !validQty(r.high)) return `${sizeLabel}: the highest amount of ${name} is not a number.`;
    const n = Number(r.normal);
    const lo = r.low.trim() ? Number(r.low) : n;
    const hi = r.high.trim() ? Number(r.high) : n;
    if (!(lo <= n && n <= hi)) return `${sizeLabel}: for ${name}, lowest ≤ normal ≤ highest.`;
  }
  return null;
}

function trimQty(value: string): string | null {
  return value.trim() === "" ? null : value.trim();
}

export type SaveLine = {
  variant_id: string | null;
  stock_item_id: string;
  qty_min: string | null;
  qty_normal: string;
  qty_max: string | null;
};

export function saveLines(variantId: string | null, rows: RecipeRowDraft[]): SaveLine[] {
  return rows.map((r) => ({
    variant_id: variantId,
    stock_item_id: r.stockItemId,
    qty_min: trimQty(r.low),
    qty_normal: r.normal.trim(),
    qty_max: trimQty(r.high),
  }));
}

/** Server lines → draft rows of one size (null = main). Equal range ends show blank. */
export function draftRows(lines: ProductionLine[], variantId: string | null): RecipeRowDraft[] {
  return lines
    .filter((l) => l.variant_id === variantId)
    .map((l) => ({
      key: newRowKey(),
      stockItemId: l.stock_item_id,
      low: Number(l.qty_min) === Number(l.qty_normal) ? "" : String(Number(l.qty_min)),
      normal: String(Number(l.qty_normal)),
      high: Number(l.qty_max) === Number(l.qty_normal) ? "" : String(Number(l.qty_max)),
    }));
}

export function makeModeLabel(mode: MakeMode): string {
  return mode === "pot" ? "Pot dish" : "One by one";
}
