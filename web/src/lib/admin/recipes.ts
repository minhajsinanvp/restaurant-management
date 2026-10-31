/**
 * Recipe per dish — docs/v2/types/inventory.md § Recipe per dish (2026-10-31).
 *
 * Admin → Stock → Recipes groups the recipe links by dish, prices each ingredient row
 * (`qty_per_sale × cost_per_unit`, 2 decimals half up, the dish cost = the sum of its rows) and
 * checks the one-form-per-dish rows before the PUT.
 */
import { moneyUnits, unitsToMoney } from "@/lib/money";

import type { MenuItem, RecipeComponent, StockItem } from "./types";

/** Highest quantity per plate the API takes (RECIPE_QTY_MAX). */
export const RECIPE_QTY_MAX = 99999;
/** Most ingredient rows in one recipe (RECIPE_MAX_ROWS). */
export const RECIPE_MAX_ROWS = 50;

export type RecipeLine = {
  stockItemId: string;
  name: string;
  unit: string;
  qty: string;
  costPerUnit: string | null;
  /** false = removed from stock, still in this recipe. */
  isActive: boolean;
};

/** The price the food cost % is taken against: the full-recipe size, else the item's price. */
export type RecipePrice = { amount: string; size: string | null; currency: string };

export type RecipeDish = {
  menuItemId: string;
  name: string;
  lines: RecipeLine[];
  cost: string;
  /** Rows whose stock item has no unit cost (left out of `cost`). */
  missingCost: number;
  price: RecipePrice | null;
  /** Whole % of `price`; null with no price, a zero price or no costed row. */
  pct: number | null;
};

const CENT_DIVISOR = BigInt(1_000_000); // (1/10 000 × 1/10 000) units → cents

/** `qty × cost per unit` to 2 decimals, half up; null when the stock item has no cost. */
export function lineCost(qty: string, costPerUnit: string | null | undefined): string | null {
  if (costPerUnit == null || String(costPerUnit).trim() === "") return null;
  const product = BigInt(moneyUnits(qty)) * BigInt(moneyUnits(costPerUnit));
  const negative = product < BigInt(0);
  const abs = negative ? -product : product;
  let cents = abs / CENT_DIVISOR;
  if ((abs % CENT_DIVISOR) * BigInt(2) >= CENT_DIVISOR) cents += BigInt(1);
  return unitsToMoney(Number(negative ? -cents : cents) * 100);
}

/** Dish cost of some rows (the sum of the rounded row costs) and how many have no cost. */
export function recipeCost(lines: readonly Pick<RecipeLine, "qty" | "costPerUnit">[]): {
  cost: string;
  missingCost: number;
} {
  let units = 0;
  let missingCost = 0;
  for (const line of lines) {
    const c = lineCost(line.qty, line.costPerUnit);
    if (c == null) missingCost += 1;
    else units += moneyUnits(c);
  }
  return { cost: unitsToMoney(units), missingCost };
}

/** Food cost as a whole % of the price; null when it can't be worked out. */
export function costPercent(cost: string, price: string | null | undefined, anyCosted: boolean): number | null {
  const p = moneyUnits(price);
  if (!anyCosted || p <= 0) return null;
  return Math.round((moneyUnits(cost) / p) * 100);
}

/** The size whose recipe share is 1 (first by sort order), else the item's own price. */
export function recipePrice(item: MenuItem): RecipePrice {
  const sizes = (item.variants ?? []).filter((v) => v.is_active !== false);
  const full = sizes
    .map((v, i) => ({ v, i }))
    .filter(({ v }) => moneyUnits(v.recipe_share ?? "1") === moneyUnits("1"))
    .sort((a, b) => (a.v.sort_order ?? 0) - (b.v.sort_order ?? 0) || a.i - b.i)[0]?.v;
  if (full) {
    return {
      amount: full.price,
      size: sizes.length > 1 ? full.name : null,
      currency: full.currency_code || item.currency_code,
    };
  }
  return { amount: item.base_price, size: null, currency: item.currency_code };
}

function lineOf(c: RecipeComponent): RecipeLine {
  return {
    stockItemId: c.stock_item,
    name: c.stock_item_name,
    unit: c.stock_item_unit ?? "",
    qty: c.qty_per_sale,
    costPerUnit: c.stock_item_cost_per_unit ?? null,
    isActive: c.stock_item_is_active !== false,
  };
}

/** Recipe links → one row per dish (dish name order, ingredients by name). */
export function groupRecipes(components: readonly RecipeComponent[], menu: readonly MenuItem[]): RecipeDish[] {
  const byItem = new Map(menu.map((m) => [m.id, m]));
  const groups = new Map<string, { name: string; lines: RecipeLine[] }>();
  for (const c of components) {
    const g = groups.get(c.menu_item) ?? { name: c.menu_item_name, lines: [] };
    g.lines.push(lineOf(c));
    groups.set(c.menu_item, g);
  }
  const dishes: RecipeDish[] = [];
  for (const [menuItemId, g] of groups) {
    const lines = [...g.lines].sort((a, b) => a.name.localeCompare(b.name));
    const { cost, missingCost } = recipeCost(lines);
    const item = byItem.get(menuItemId);
    const price = item ? recipePrice(item) : null;
    dishes.push({
      menuItemId,
      name: item?.name ?? g.name,
      lines,
      cost,
      missingCost,
      price,
      pct: costPercent(cost, price?.amount, missingCost < lines.length),
    });
  }
  return dishes.sort((a, b) => a.name.localeCompare(b.name));
}

/** Number of dishes with a recipe (the Recipes tab count). */
export function recipeDishCount(components: readonly RecipeComponent[]): number {
  return new Set(components.map((c) => c.menu_item)).size;
}

// --- the form --------------------------------------------------------------------------

export type RecipeRow = { key: string; stockItemId: string; qty: string };

/** A stock item the form can pick: the shop's active items + removed ones already in the dish. */
export type RecipeStockOption = {
  id: string;
  name: string;
  unit: string;
  costPerUnit: string | null;
  isActive: boolean;
};

export function stockOptions(stock: readonly StockItem[], dish: RecipeDish | null): RecipeStockOption[] {
  const out: RecipeStockOption[] = stock
    .filter((s) => s.is_active !== false)
    .map((s) => ({ id: s.id, name: s.name, unit: s.unit, costPerUnit: s.cost_per_unit, isActive: true }));
  const have = new Set(out.map((o) => o.id));
  for (const line of dish?.lines ?? []) {
    if (have.has(line.stockItemId)) continue;
    out.push({ id: line.stockItemId, name: line.name, unit: line.unit, costPerUnit: line.costPerUnit, isActive: false });
  }
  return out.sort((a, b) => a.name.localeCompare(b.name));
}

let rowSeq = 0;
export function newRowKey(): string {
  rowSeq += 1;
  return `r${rowSeq}`;
}

/** The form's rows for a dish (its ingredients), or one empty row for a new recipe. */
export function rowsForDish(dish: RecipeDish | null): RecipeRow[] {
  if (!dish || dish.lines.length === 0) return [{ key: newRowKey(), stockItemId: "", qty: "" }];
  return dish.lines.map((l) => ({ key: newRowKey(), stockItemId: l.stockItemId, qty: trimQty(l.qty) }));
}

/** "0.200" → "0.2", "1.000" → "1" (what the owner typed, not the API's 3 places). */
export function trimQty(qty: string): string {
  if (!/^\d+\.\d+$/.test(qty)) return qty;
  return qty.replace(/0+$/, "").replace(/\.$/, "");
}

/** The first stock item not already used in the rows ("" when every one is used). */
export function nextFreeStock(rows: readonly RecipeRow[], options: readonly RecipeStockOption[]): string {
  const used = new Set(rows.map((r) => r.stockItemId));
  return options.find((o) => o.isActive && !used.has(o.id))?.id ?? "";
}

const QTY_RE = /^(\d+(\.\d{0,3})?|\.\d{1,3})$/;

/** A quantity per plate the API takes: > 0, ≤ 99 999, at most 3 decimals. */
export function validQty(raw: string): boolean {
  const qty = raw.trim();
  if (!QTY_RE.test(qty)) return false;
  const n = Number(qty);
  return n > 0 && n <= RECIPE_QTY_MAX && moneyUnits(qty) >= 10; // 0.001 = 10 units
}

/** The first problem with the rows in plain words, or null when they can be saved. */
export function recipeRowsError(rows: readonly RecipeRow[], options: readonly RecipeStockOption[]): string | null {
  const byId = new Map(options.map((o) => [o.id, o]));
  const filled = rows.filter((r) => r.stockItemId || r.qty.trim());
  if (filled.length === 0) return "Add at least one ingredient.";
  if (filled.length > RECIPE_MAX_ROWS) return `A recipe can have at most ${RECIPE_MAX_ROWS} ingredients.`;
  const seen = new Set<string>();
  for (const row of filled) {
    if (!row.stockItemId) return "Choose an ingredient on every row, or remove the empty row.";
    const name = byId.get(row.stockItemId)?.name ?? "an ingredient";
    if (seen.has(row.stockItemId)) return `${name} is in the recipe twice.`;
    seen.add(row.stockItemId);
    if (!validQty(row.qty)) return `Enter how much ${name} one plate uses (more than 0, up to 3 decimals).`;
  }
  return null;
}

/** PUT body; rows left completely empty are skipped. */
export function recipeBody(rows: readonly RecipeRow[]): {
  components: { stock_item_id: string; qty_per_sale: string }[];
} {
  return {
    components: rows
      .filter((r) => r.stockItemId)
      .map((r) => ({ stock_item_id: r.stockItemId, qty_per_sale: r.qty.trim() })),
  };
}

/** Live cost of the form's rows (rows without an ingredient or a valid quantity left out). */
export function rowsCost(rows: readonly RecipeRow[], options: readonly RecipeStockOption[]): {
  cost: string;
  missingCost: number;
  costed: number;
} {
  const byId = new Map(options.map((o) => [o.id, o]));
  const lines = rows
    .filter((r) => r.stockItemId && validQty(r.qty))
    .map((r) => ({ qty: r.qty.trim(), costPerUnit: byId.get(r.stockItemId)?.costPerUnit ?? null }));
  const { cost, missingCost } = recipeCost(lines);
  return { cost, missingCost, costed: lines.length - missingCost };
}
