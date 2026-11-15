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
import { contactBody, hasContact, type ParcelContact } from "@/lib/pos/parcelContact";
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
  /**
   * The shop's Tax (GST) switch (`settings.tax`); false = no GST on new bills (Bill of supply,
   * plan-modules.md). Left out = not known: the regime decides, as before.
   */
  tax_enabled?: boolean;
  prices_include_tax?: boolean;
  packing_charge_enabled?: boolean;
};

export type QuickTotals = {
  subtotal: string;
  /** Bill discount money (0.00 without one). */
  discount: string;
  packing: string;
  tax: string;
  round_off: string;
  total: string;
};

/**
 * Bill discount on a quick sale (quick-bill.md § Discount and split pay): `value` is the
 * percent or the money off; `reason` is required by the server.
 */
export type QuickDiscount = {
  type: "percent" | "fixed";
  value: string;
  reason: string;
};

const NO_TAX_REGIMES = new Set(["composition", "unregistered"]);

/** round(n / d) half-up for n ≥ 0, d > 0 (integers). */
function divHalfUp(n: number, d: number): number {
  return Math.floor((2 * n + d) / (2 * d));
}

/**
 * Bill discount in paise on `nets` paise (`services._compute_charge_amount`): percent of the
 * nets rounded half-up, or the fixed money; never more than the nets.
 */
export function discountPaise(nets: number, discount: Pick<QuickDiscount, "type" | "value"> | null | undefined): number {
  if (!discount || nets <= 0) return 0;
  const units = Math.max(0, moneyUnits(discount.value));
  // units = value × 10 000; percent: nets × value / 100 = nets × units / 1 000 000.
  const off = discount.type === "percent" ? divHalfUp(nets * units, 1_000_000) : Math.round(units / 100);
  return Math.min(off, nets);
}

/**
 * `tax_engine.allocate` in paise: `amount` split across `weights` in proportion, each share
 * floored, the paise left over handed to the largest remainders first (then the larger
 * weight, then the earlier line). Shares sum to `amount` exactly.
 */
export function allocatePaise(amount: number, weights: readonly number[]): number[] {
  const total = weights.reduce((s, w) => s + w, 0);
  if (amount <= 0 || total <= 0) return weights.map(() => 0);
  const shares = weights.map((w) => Math.floor((amount * w) / total));
  const rems = weights.map((w, i) => amount * w - shares[i] * total);
  let left = amount - shares.reduce((s, v) => s + v, 0);
  const order = weights.map((_, i) => i).sort((a, b) => rems[b] - rems[a] || weights[b] - weights[a] || a - b);
  for (const i of order) {
    if (left <= 0) break;
    shares[i] += 1;
    left -= 1;
  }
  return shares;
}

/**
 * Bill total for a counter sale — `tax_engine.compute_bill` with an optional bill discount,
 * no service charge, no item adjustments and the outlet's own state (CGST + SGST). The
 * discount is sized on Σ line subtotals and allocated to the lines like the server; packing is
 * never discounted. Integer paise throughout, ROUND_HALF_UP like the server. INR rounds the
 * grand total to the rupee; composition / unregistered INR shops, and shops with the Tax switch
 * off, collect no tax; other currencies charge one tax.
 */
export function estimateQuickTotal(
  cart: readonly QuickCartLine[],
  ctx: QuickTaxContext,
  opts: { parcel?: boolean; discount?: Pick<QuickDiscount, "type" | "value"> | null } = {},
): QuickTotals {
  const gst = (ctx.currency_code || "INR").toUpperCase() === "INR";
  const collectTax = ctx.tax_enabled !== false && !(gst && NO_TAX_REGIMES.has(ctx.tax_regime || "regular"));
  const inclusive = !!ctx.prices_include_tax;
  const packingOn = !!opts.parcel && !!ctx.packing_charge_enabled;

  // moneyUnits = 1/10 000; the API's 2-dp amounts are whole paise (÷ 100).
  const subs = cart.map((line) => Math.round((moneyUnits(line.unit_price) * line.qty) / 100));
  const nets = subs.reduce((s, v) => s + v, 0);
  const discount = discountPaise(nets, opts.discount);
  const shares = allocatePaise(discount, subs);

  let subtotal = 0;
  let packing = 0;
  let taxable = 0;
  let tax = 0;
  cart.forEach((line, i) => {
    const sub = subs[i];
    const pk = packingOn ? Math.max(0, Math.round((moneyUnits(line.packing_unit) * line.qty) / 100)) : 0;
    const base = sub - shares[i] + pk;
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
  });
  const exact = taxable + tax;
  const total = gst ? divHalfUp(exact, 100) * 100 : exact;
  const toMoney = (paise: number) => unitsToMoney(paise * 100);
  return {
    subtotal: toMoney(subtotal),
    discount: toMoney(discount),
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
  /** Split pay: every part but the last has an amount; the last takes the rest. */
  payments?: SplitPart[];
  discount?: QuickDiscount;
  expected_total?: string;
  is_parcel: boolean;
  /** "Takeaway" when parcel, else "Counter": the KOT, kitchen screen and Unpaid bills show it. */
  table_label: string;
  /** Parcel contact (takeaway-tokens.md § Parcel contact): sent only on a takeaway that has one. */
  parcel_name?: string;
  parcel_phone?: string;
};

/** One part of a split pay as the API takes it (`amount` left out on the last part). */
export type SplitPart = { method: QuickPayMethod; amount?: string };

/** Split pay as the cashier set it: the typed cash part, the rest on UPI or card. */
export type QuickSplit = { cash: string; rest: Exclude<QuickPayMethod, "cash"> };

/** API parts for a split: cash first (typed), then the rest. */
export function splitParts(split: QuickSplit): SplitPart[] {
  return [{ method: "cash", amount: unitsToMoney(moneyUnits(split.cash)) }, { method: split.rest }];
}

/** What the rest comes to on `total` (never below 0). */
export function splitRest(total: string, cash: string): string {
  return unitsToMoney(Math.max(0, moneyUnits(total) - Math.max(0, moneyUnits(cash))));
}

/** Staff-readable reason the cash part can't be used, or null: > 0 and below the total. */
export function splitCashError(total: string, cash: string): string | null {
  const c = moneyUnits(cash);
  if (!cash.trim() || !(c > 0)) return "Type the cash part.";
  if (c >= moneyUnits(total)) return "The cash part covers the whole bill — use Cash.";
  return null;
}

/** Quick cash parts for a split of `total`: half (to the rupee, down), then 100 / 200 / 500 / 1000 below it. */
export function splitCashChips(total: string): string[] {
  const t = moneyUnits(total) / 10000;
  if (!(t > 1)) return [];
  const out: number[] = [];
  const half = Math.floor(t / 2);
  if (half > 0) out.push(half);
  for (const note of [100, 200, 500, 1000]) if (note < t && !out.includes(note)) out.push(note);
  return out.slice(0, 5).map((v) => unitsToMoney(v * 10000));
}

/** "Cash ₹500.00 + UPI ₹237.10" for the Last bill strip and the Pay button. */
export function splitLabel(
  split: QuickSplit,
  total: string,
  money: (v: string | number | null | undefined) => string,
): string {
  return `Cash ${money(split.cash)} + ${split.rest === "upi" ? "UPI" : "Card"} ${money(splitRest(total, split.cash))}`;
}

/** "10%" or "₹50" — the Discount button and the slip line. */
export function quickDiscountShort(
  discount: Pick<QuickDiscount, "type" | "value">,
  money: (v: string | number | null | undefined) => string,
): string {
  const trimmed = unitsToMoney(moneyUnits(discount.value), 0);
  return discount.type === "percent" ? `${trimmed}%` : money(discount.value).replace(/\.00$/, "");
}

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
    /** Split pay (action "pay"): sent as `payments` instead of `payment`. */
    split?: QuickSplit | null;
    /** Bill discount (actions "pay" / "bill"; never sent with "hold"). */
    discount?: QuickDiscount | null;
    expectedTotal?: string;
    parcel?: boolean;
    /** Takeaway only: who to call when it is ready. */
    contact?: ParcelContact | null;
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
  if (opts.action === "pay" && opts.split) {
    body.payments = splitParts(opts.split);
  } else if (opts.action === "pay") {
    body.payment = {
      method: opts.method ?? "cash",
      ...(opts.reference?.trim() ? { reference: opts.reference.trim().slice(0, 64) } : {}),
    };
  }
  if (opts.discount && opts.action !== "hold") {
    body.discount = {
      type: opts.discount.type,
      value: unitsToMoney(moneyUnits(opts.discount.value)),
      reason: opts.discount.reason.trim().slice(0, 255),
    };
  }
  if (opts.expectedTotal && opts.action !== "hold") body.expected_total = opts.expectedTotal;
  if (opts.parcel && opts.contact && hasContact(opts.contact)) Object.assign(body, contactBody(opts.contact));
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

/** Where the POS opens: Quick bill, the Floor, or Open orders. */
export type PosHomePath = "/pos/counter" | "/pos/floor" | "/pos/open";

/**
 * Where the POS opens. A role that can bill gets the device's last choice, else Quick bill when
 * the shop has no Tables module (and never the Floor while Tables is off). A role that can't
 * bill gets the Floor, or Open orders in a shop without Tables (plan-modules.md § UI gating).
 */
export function posHomePath(opts: {
  canBill: boolean;
  /** `tables.floor` switched on; null = not known yet (→ Floor, the old default). */
  hasTables: boolean | null;
  saved: PosHome | null;
}): PosHomePath {
  const noTables = opts.hasTables === false;
  if (!opts.canBill) return noTables ? "/pos/open" : "/pos/floor";
  if (noTables) return "/pos/counter";
  if (opts.saved) return opts.saved === "counter" ? "/pos/counter" : "/pos/floor";
  return "/pos/floor";
}

/** Same rule as the server (`billing_permissions.user_can_create_bills`). */
export function roleCanBill(role: string | null | undefined, waitersCanBill: boolean): boolean {
  if (!role) return false;
  if (role === "waiter") return waitersCanBill;
  return ["owner", "manager", "cashier"].includes(role);
}
