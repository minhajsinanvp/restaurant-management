/**
 * Quick bill (counter mode) — pure helpers for `/pos/counter`. Contract:
 * docs/v2/types/quick-bill.md.
 *
 * The cart lives on the device until the cashier pays; one `POST /orders/quick-sale/` then
 * makes the order, bills, pays and closes it. The total shown on the Cash / UPI buttons is
 * worked out here (`estimateQuickTotal`, the counter-sale case of `billing/tax_engine.py`) and
 * checked by the server (`expected_total` → 409 `total_changed`).
 */
import { lineModifierNames } from "@/lib/lineModifiers";
import { moneyUnits, unitsToMoney } from "@/lib/money";
import { isRequiredGroup, itemModifierGroups } from "@/lib/pos/modifiers";
import type { MenuItem } from "@/lib/pos/types";

export type QuickPayMethod = "cash" | "upi" | "card";

/** One cart row. Same item + size + options + note merges into one row. */
export type QuickCartLine = {
  key: string;
  menu_item_id: string;
  variant_id: string | null;
  /** "Tea", "Juice (Large)". */
  name: string;
  /** Option names, shown as "+ Extra cheese". */
  modifier_names: string[];
  modifier_option_ids: string[];
  kitchen_note: string;
  /** Per unit, incl. options ("45.00"). */
  unit_price: string;
  qty: number;
  /** Combined GST % from the menu (`tax_rate`), "5.00". */
  tax_rate: string;
  /** Per-unit parcel packing charge (packing-charge.md), "0.00" when none. */
  packing_unit: string;
};

export const QUICK_MAX_QTY = 999;
export const QUICK_MAX_LINES = 100;

/** Words of a name for search: lower case, split on spaces and punctuation. */
function nameWords(name: string): string[] {
  return name
    .toLowerCase()
    .split(/[\s\-_/(),.&+:;'"]+/)
    .filter(Boolean);
}

/**
 * Quick bill search (quick-bill.md "Adding" → Search order): 1. short code exactly, 2. the first
 * letters of consecutive words ("km" → Kanthari mandhi), 3. a word starting with the text, 4. the
 * name containing it. Within a rank: top sellers first (`topRank`: id → place), then menu order.
 */
export function searchMenu<T extends Pick<MenuItem, "id" | "name" | "short_code">>(
  items: readonly T[],
  query: string,
  topRank?: ReadonlyMap<string, number>,
): T[] {
  const q = query.trim().toLowerCase();
  if (!q) return [...items];
  const compact = q.replace(/\s+/g, "");
  const scored: { item: T; rank: number; top: number; index: number }[] = [];
  items.forEach((item, index) => {
    const name = item.name.toLowerCase();
    const words = nameWords(item.name);
    let rank = -1;
    if (item.short_code && item.short_code.toLowerCase() === compact) rank = 0;
    else if (compact.length >= 2 && words.map((w) => w[0]).join("").includes(compact)) rank = 1;
    else if (words.some((w) => w.startsWith(q)) || name.startsWith(q)) rank = 2;
    else if (name.includes(q)) rank = 3;
    if (rank < 0) return;
    scored.push({ item, rank, top: topRank?.get(item.id) ?? Number.POSITIVE_INFINITY, index });
  });
  scored.sort((a, b) => a.rank - b.rank || a.top - b.top || a.index - b.index);
  return scored.map((s) => s.item);
}

/**
 * Menu list instead of photo cards (quick-bill.md "Layout"): fewer than half of the items have
 * a photo, so cards would mostly show an empty photo space.
 */
export function prefersMenuList(items: readonly Pick<MenuItem, "image_url">[]): boolean {
  if (items.length === 0) return false;
  const withPhoto = items.filter((m) => (m.image_url ?? "").trim() !== "").length;
  return withPhoto * 2 < items.length;
}

/** "₹140.00–₹520.00" → "₹140–₹520": whole amounts lose ".00" (menu list prices). */
export function compactPriceText(text: string): string {
  return text.replace(/\.00(?!\d)/g, "");
}

/** Rows grouped under category names in chip order; items of other / no category go last. */
export function groupMenuRows<T extends Pick<MenuItem, "category_name">>(
  items: readonly T[],
  categoryOrder: readonly string[],
): { name: string; items: T[] }[] {
  const known = new Set(categoryOrder);
  const groups = categoryOrder
    .map((name) => ({ name, items: items.filter((m) => m.category_name === name) }))
    .filter((g) => g.items.length > 0);
  const rest = items.filter((m) => !known.has(m.category_name));
  if (rest.length) groups.push({ name: "Other", items: rest });
  return groups;
}

/** A tile tap adds at once, unless the item needs a choice (2+ sizes or a required option). */
export function quickAddNeedsSheet(item: Pick<MenuItem, "variants" | "modifier_groups">): boolean {
  if (item.variants.length > 1) return true;
  return itemModifierGroups(item).some(isRequiredGroup);
}

function cartKey(itemId: string, variantId: string | null, optionIds: string[], note: string): string {
  return [itemId, variantId ?? "", [...optionIds].sort().join(","), note.trim()].join("|");
}

/** Plain add (tile tap): the one size, no options. */
export function cartEntryForItem(item: MenuItem): Omit<QuickCartLine, "key" | "qty"> {
  const variant = item.variants.length === 1 ? item.variants[0] : null;
  return {
    menu_item_id: item.id,
    variant_id: variant?.id ?? null,
    name: variant ? `${item.name} (${variant.name})` : item.name,
    modifier_names: [],
    modifier_option_ids: [],
    kitchen_note: "",
    unit_price: variant?.price ?? item.base_price,
    tax_rate: item.tax_rate ?? "0",
    packing_unit: item.packing_charge ?? "0.00",
  };
}

/**
 * Entry for a size picked in the add-item sheet, with its options (ids in server order) and
 * note. `unit_price` = size / base price + Σ picked option prices.
 */
export function cartEntryFromSheet(
  item: MenuItem,
  variantId: string | null,
  optionIds: string[],
  kitchenNote: string,
): Omit<QuickCartLine, "key" | "qty"> {
  const variant = variantId ? item.variants.find((v) => v.id === variantId) ?? null : null;
  const picked = new Set(optionIds);
  const options = itemModifierGroups(item)
    .flatMap((g) => g.options)
    .filter((o) => picked.has(o.id));
  const base = variant?.price ?? item.base_price;
  return {
    menu_item_id: item.id,
    variant_id: variant?.id ?? null,
    name: variant ? `${item.name} (${variant.name})` : item.name,
    modifier_names: lineModifierNames(options.map((o) => ({ name: o.name, price: o.price }))),
    modifier_option_ids: optionIds,
    kitchen_note: kitchenNote.trim(),
    unit_price: unitsToMoney(options.reduce((sum, o) => sum + moneyUnits(o.price), moneyUnits(base))),
    tax_rate: item.tax_rate ?? "0",
    packing_unit: item.packing_charge ?? "0.00",
  };
}

function clampQty(qty: number): number {
  return Math.max(0, Math.min(QUICK_MAX_QTY, Math.floor(qty)));
}

/** Add `qty` of an entry; merges into an equal row (new rows go to the bottom). */
export function addToCart(
  cart: readonly QuickCartLine[],
  entry: Omit<QuickCartLine, "key" | "qty">,
  qty = 1,
): QuickCartLine[] {
  const key = cartKey(entry.menu_item_id, entry.variant_id, entry.modifier_option_ids, entry.kitchen_note);
  const at = cart.findIndex((l) => l.key === key);
  if (at >= 0) {
    return cart.map((l, i) => (i === at ? { ...l, qty: clampQty(l.qty + qty) || l.qty } : l));
  }
  const n = clampQty(qty);
  if (n === 0 || cart.length >= QUICK_MAX_LINES) return [...cart];
  return [...cart, { ...entry, key, qty: n }];
}

/** Set a row's quantity; 0 removes it. */
export function setCartQty(cart: readonly QuickCartLine[], key: string, qty: number): QuickCartLine[] {
  const n = clampQty(qty);
  if (n === 0) return cart.filter((l) => l.key !== key);
  return cart.map((l) => (l.key === key ? { ...l, qty: n } : l));
}

export function cartCount(cart: readonly QuickCartLine[]): number {
  return cart.reduce((sum, l) => sum + l.qty, 0);
}

/** The shop switches the counter total depends on (`GET /tenant/settings/`). */
export type QuickTaxContext = {
  currency_code: string;
  /** "regular" | "specified_premises" | "composition" | "unregistered". */
  tax_regime?: string;
  prices_include_tax?: boolean;
  packing_charge_enabled?: boolean;
};

export type QuickTotals = {
  subtotal: string;
  packing: string;
  tax: string;
  round_off: string;
  total: string;
};

const NO_TAX_REGIMES = new Set(["composition", "unregistered"]);

/** round(n / d) half-up for n ≥ 0, d > 0 (integers). */
function divHalfUp(n: number, d: number): number {
  return Math.floor((2 * n + d) / (2 * d));
}

/**
 * Bill total for a counter sale — `tax_engine.compute_bill` with no bill discount, no service
 * charge, no item adjustments and the outlet's own state (CGST + SGST). Integer paise
 * throughout, ROUND_HALF_UP like the server. INR rounds the grand total to the rupee;
 * composition / unregistered INR shops collect no tax; other currencies charge one tax.
 */
export function estimateQuickTotal(
  cart: readonly QuickCartLine[],
  ctx: QuickTaxContext,
  opts: { parcel?: boolean } = {},
): QuickTotals {
  const gst = (ctx.currency_code || "INR").toUpperCase() === "INR";
  const collectTax = !(gst && NO_TAX_REGIMES.has(ctx.tax_regime || "regular"));
  const inclusive = !!ctx.prices_include_tax;
  const packingOn = !!opts.parcel && !!ctx.packing_charge_enabled;

  let subtotal = 0;
  let packing = 0;
  let taxable = 0;
  let tax = 0;
  for (const line of cart) {
    // moneyUnits = 1/10 000; the API's 2-dp amounts are whole paise (÷ 100).
    const sub = Math.round((moneyUnits(line.unit_price) * line.qty) / 100);
    const pk = packingOn ? Math.max(0, Math.round((moneyUnits(line.packing_unit) * line.qty) / 100)) : 0;
    const base = sub + pk;
    // Rate in hundredths of a percent (5.00 % → 500) keeps the maths in integers.
    const rateH = Math.max(0, Math.round(moneyUnits(line.tax_rate) / 100));
    let lineTax = 0;
    if (collectTax && rateH > 0) {
      if (gst) {
        // CGST = SGST = base × (rate / 2) / divisor, each rounded.
        const half = divHalfUp(base * rateH, inclusive ? 2 * (10000 + rateH) : 20000);
        lineTax = 2 * half;
      } else {
        lineTax = divHalfUp(base * rateH, inclusive ? 10000 + rateH : 10000);
      }
    }
    subtotal += sub;
    packing += pk;
    taxable += inclusive ? base - lineTax : base;
    tax += lineTax;
  }
  const exact = taxable + tax;
  const total = gst ? divHalfUp(exact, 100) * 100 : exact;
  const toMoney = (paise: number) => unitsToMoney(paise * 100);
  return {
    subtotal: toMoney(subtotal),
    packing: toMoney(packing),
    tax: toMoney(tax),
    round_off: toMoney(total - exact),
    total: toMoney(total),
  };
}

/** Notes a customer is likely to hand over for this total: next 10 / 50 / 100, then 200 / 500 / 1000
 * (no ₹2,000: the RBI withdrew it in 2023). */
export function cashGivenChips(total: string): string[] {
  const t = moneyUnits(total) / 10000;
  if (!(t > 0)) return [];
  const out: number[] = [];
  const push = (v: number) => {
    if (v > t && !out.includes(v)) out.push(v);
  };
  push(Math.ceil(t / 10) * 10);
  push(Math.ceil(t / 50) * 50);
  push(Math.ceil(t / 100) * 100);
  for (const note of [200, 500, 1000]) push(note);
  return out
    .sort((a, b) => a - b)
    .slice(0, 4)
    .map((v) => unitsToMoney(v * 10000));
}

/** Change to return, or null when nothing (or not enough) was given. */
export function changeDue(total: string, given: string): string | null {
  const g = moneyUnits(given);
  const t = moneyUnits(total);
  if (!(g > 0) || g < t) return null;
  return unitsToMoney(g - t);
}

export type QuickSaleAction = "pay" | "bill" | "hold";

export type QuickSaleBody = {
  client_uuid: string;
  action: QuickSaleAction;
  lines: {
    menu_item_id: string;
    variant_id: string | null;
    quantity: string;
    modifier_option_ids?: string[];
    kitchen_note?: string;
  }[];
  payment?: { method: QuickPayMethod; reference?: string };
  expected_total?: string;
  is_parcel: boolean;
  /** "Takeaway" when parcel, else "Counter": the KOT, kitchen screen and Unpaid bills show it. */
  table_label: string;
};

/** Order labels of a quick sale (quick-bill.md "Cart": Eat here / Takeaway). */
export const QUICK_COUNTER_LABEL = "Counter";
export const QUICK_TAKEAWAY_LABEL = "Takeaway";

export function buildQuickSaleBody(
  cart: readonly QuickCartLine[],
  opts: {
    clientUuid: string;
    action: QuickSaleAction;
    method?: QuickPayMethod;
    reference?: string;
    expectedTotal?: string;
    parcel?: boolean;
  },
): QuickSaleBody {
  const body: QuickSaleBody = {
    client_uuid: opts.clientUuid,
    action: opts.action,
    lines: cart.map((l) => ({
      menu_item_id: l.menu_item_id,
      variant_id: l.variant_id,
      quantity: String(l.qty),
      ...(l.modifier_option_ids.length ? { modifier_option_ids: l.modifier_option_ids } : {}),
      ...(l.kitchen_note ? { kitchen_note: l.kitchen_note } : {}),
    })),
    is_parcel: !!opts.parcel,
    table_label: opts.parcel ? QUICK_TAKEAWAY_LABEL : QUICK_COUNTER_LABEL,
  };
  if (opts.action === "pay") {
    body.payment = {
      method: opts.method ?? "cash",
      ...(opts.reference?.trim() ? { reference: opts.reference.trim().slice(0, 64) } : {}),
    };
  }
  if (opts.expectedTotal && opts.action !== "hold") body.expected_total = opts.expectedTotal;
  return body;
}

/** The body a queued (offline) sale replays: no `expected_total`, so a price change can't refuse it. */
export function offlineQuickSaleBody(body: QuickSaleBody): QuickSaleBody {
  const rest = { ...body };
  delete rest.expected_total;
  return rest;
}

/** `details.total` (or `details.amount_due`) of a 409 `total_changed`, else null. */
export function changedTotal(details: unknown): string | null {
  if (!details || typeof details !== "object") return null;
  const d = details as Record<string, unknown>;
  const v = d.total ?? d.amount_due;
  return typeof v === "string" || typeof v === "number" ? String(v) : null;
}

// ---- Where the POS opens (Quick bill or Floor), per device ----------------------------

export type PosHome = "counter" | "floor";

const HOME_KEY = "meelmate.pos.home";

export function loadPosHome(): PosHome | null {
  try {
    const v = window.localStorage.getItem(HOME_KEY);
    return v === "counter" || v === "floor" ? v : null;
  } catch {
    return null;
  }
}

export function savePosHome(home: PosHome): void {
  try {
    window.localStorage.setItem(HOME_KEY, home);
  } catch {
    /* per-device convenience only */
  }
}

/**
 * `/pos/counter` or `/pos/floor`. A role that can't bill always gets Floor. Otherwise the
 * device's last choice, else Quick bill when the shop has no Tables module.
 */
export function posHomePath(opts: {
  canBill: boolean;
  /** `tables.floor` switched on; null = not known yet (→ Floor, the old default). */
  hasTables: boolean | null;
  saved: PosHome | null;
}): "/pos/counter" | "/pos/floor" {
  if (!opts.canBill) return "/pos/floor";
  if (opts.saved) return opts.saved === "counter" ? "/pos/counter" : "/pos/floor";
  return opts.hasTables === false ? "/pos/counter" : "/pos/floor";
}

/** Same rule as the server (`billing_permissions.user_can_create_bills`). */
export function roleCanBill(role: string | null | undefined, waitersCanBill: boolean): boolean {
  if (!role) return false;
  if (role === "waiter") return waitersCanBill;
  return ["owner", "manager", "cashier"].includes(role);
}
