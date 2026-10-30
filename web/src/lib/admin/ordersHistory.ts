/**
 * Admin → Orders → All orders: every order of the period as a card with what happened to it
 * (`GET /reporting/orders/`, docs/v2/types/reporting.md § Orders history). Types from the
 * contract plus the pure helpers behind the cards (pill, tags, items, times) and the filters.
 */

import { formatMoney } from "@/lib/admin/dayReport";
import { formatDateTime, formatTime } from "@/lib/datetime";
import { moneyUnits } from "@/lib/money";
import { staffRefName, type StaffRef } from "@/lib/staffRef";

export type OrderState = "open" | "unpaid" | "paid" | "cancelled";
export type OrderKind = "table" | "token" | "parcel";
export type OrderPayMethod = "cash" | "upi" | "card";

export type OrderHistoryItem = { name: string; quantity: string; modifiers: string[] };

export type OrderHistoryRow = {
  id: string;
  number: string;
  state: OrderState;
  /** The order's own status (open / in_kitchen / ready / served / billed / cancelled). */
  status: string;
  table_label: string;
  token_label: string;
  is_parcel: boolean;
  is_quick_bill: boolean;
  taken_by: StaffRef | null;
  created_at: string;
  paid_at: string | null;
  bill_printed_at: string | null;
  /** Non-void lines, oldest first, at most 6 (cancelled: every line). */
  items: OrderHistoryItem[];
  /** Lines past those in `items`. */
  items_more: number;
  quantity: string;
  total: string;
  amount_due: string;
  currency_code: string;
  payments: { method: OrderPayMethod; amount: string }[];
  bill: { id: string; number: string; count: number } | null;
  minutes_to_paid: number | null;
  kitchen_minutes: number | null;
  kitchen_slow: boolean;
  discount: string;
  voided_items: number;
  reprints: number;
  sent_to_kitchen: boolean;
};

export type OrderStateCounts = Record<"all" | OrderState, number>;

export type OrdersSummary = {
  paid_total: string;
  paid_orders: number;
  average_bill: string | null;
  usual_minutes_to_paid: number | null;
  usual_kitchen_minutes: number | null;
  currency_code: string;
};

export type OrdersMeta = {
  count: number;
  limit: number;
  offset: number;
  date_from: string;
  date_to: string;
  timezone: string;
  counts: OrderStateCounts;
  summary: OrdersSummary | null;
};

/** Cards per page (Load more adds this many). */
export const ORDERS_PAGE = 60;

/** Lines named on a card before "+ N more". */
export const CARD_ITEMS = 3;

export type OrdersFilters = {
  from: string;
  to: string;
  state: OrderState | "";
  kind: OrderKind | "";
  /** "" any, a staff id, `me` or `none` (not recorded). */
  takenBy: string;
};

/** `from=…&to=…&state=paid&kind=token&taken_by=…&limit=60&offset=0` (blank filters left out). */
export function ordersQuery(f: OrdersFilters, offset = 0, limit = ORDERS_PAGE): string {
  const q = new URLSearchParams();
  if (f.from) q.set("from", f.from);
  if (f.to) q.set("to", f.to);
  if (f.state) q.set("state", f.state);
  if (f.kind) q.set("kind", f.kind);
  if (f.takenBy) q.set("taken_by", f.takenBy);
  q.set("limit", String(limit));
  q.set("offset", String(Math.max(0, offset)));
  return q.toString();
}

/** True when a state, kind or waiter filter narrows the list (not the dates). */
export function hasNarrowingFilter(f: OrdersFilters): boolean {
  return Boolean(f.state || f.kind || f.takenBy);
}

function num(v: unknown, fallback = 0): number {
  const n = typeof v === "number" ? v : typeof v === "string" && v.trim() ? Number(v) : NaN;
  return Number.isFinite(n) ? n : fallback;
}

function numOrNull(v: unknown): number | null {
  if (v === null || v === undefined || v === "") return null;
  const n = num(v, NaN);
  return Number.isFinite(n) ? n : null;
}

function str(v: unknown, fallback = ""): string {
  return typeof v === "string" ? v : typeof v === "number" ? String(v) : fallback;
}

function obj(v: unknown): Record<string, unknown> | null {
  return v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
}

/** The envelope's `meta` (counts + summary) read defensively; null when it has none. */
export function readOrdersMeta(meta: Record<string, unknown> | null | undefined): OrdersMeta | null {
  if (!meta) return null;
  const counts = obj(meta.counts);
  const summary = obj(meta.summary);
  if (!counts && !summary && meta.count === undefined) return null;
  return {
    count: num(meta.count),
    limit: num(meta.limit, ORDERS_PAGE),
    offset: num(meta.offset),
    date_from: str(meta.date_from),
    date_to: str(meta.date_to),
    timezone: str(meta.timezone),
    counts: {
      all: num(counts?.all),
      open: num(counts?.open),
      unpaid: num(counts?.unpaid),
      paid: num(counts?.paid),
      cancelled: num(counts?.cancelled),
    },
    summary: summary
      ? {
          paid_total: str(summary.paid_total, "0.00"),
          paid_orders: num(summary.paid_orders),
          average_bill: summary.average_bill === null || summary.average_bill === undefined ? null : str(summary.average_bill),
          usual_minutes_to_paid: numOrNull(summary.usual_minutes_to_paid),
          usual_kitchen_minutes: numOrNull(summary.usual_kitchen_minutes),
          currency_code: str(summary.currency_code),
        }
      : null,
  };
}

/** State chips, in the design's order; `count` reads `meta.counts`. */
export const STATE_CHIPS: { value: OrderState | ""; label: string; count: keyof OrderStateCounts }[] = [
  { value: "", label: "All", count: "all" },
  { value: "open", label: "Open", count: "open" },
  { value: "unpaid", label: "Unpaid", count: "unpaid" },
  { value: "paid", label: "Paid", count: "paid" },
  { value: "cancelled", label: "Cancelled", count: "cancelled" },
];

/** Kind chips: one at a time, tap the lit one again for any kind. */
export const KIND_CHIPS: { value: OrderKind; label: string }[] = [
  { value: "table", label: "Table" },
  { value: "token", label: "Token" },
  { value: "parcel", label: "Parcel" },
];

/** "2.000" → "2", "0.500" → "0.5" (quantities without trailing zeros). */
export function plainQty(raw: string | number): string {
  const n = Number(raw);
  return Number.isFinite(n) ? String(n) : String(raw);
}

/** "5 items" / "1 item" / "2.5 items" from the order's Σ quantity. */
export function itemCountText(quantity: string | number): string {
  const n = Number(quantity);
  return `${plainQty(quantity)} ${n === 1 ? "item" : "items"}`;
}

/** "2 × Chicken biriyani". */
export function itemText(item: Pick<OrderHistoryItem, "name" | "quantity">): string {
  return `${plainQty(item.quantity)} × ${item.name}`;
}

/** The lines a card names and how many more there are ("+ N more"). */
export function cardItems(
  row: Pick<OrderHistoryRow, "items" | "items_more">,
  shown = CARD_ITEMS,
): { items: OrderHistoryItem[]; more: number } {
  const items = row.items.slice(0, Math.max(0, shown));
  return { items, more: row.items.length - items.length + Math.max(0, row.items_more || 0) };
}

export function moreItemsText(more: number): string {
  return `+ ${more} more`;
}

/** "2 × Chicken biriyani (Extra raita), 1 × Lime soda, + 2 more" — the card's items as text. */
export function orderItemsText(row: Pick<OrderHistoryRow, "items" | "items_more">, shown = CARD_ITEMS): string {
  const { items, more } = cardItems(row, shown);
  const parts = items.map((i) => {
    const mods = (i.modifiers ?? []).filter(Boolean);
    return mods.length ? `${itemText(i)} (${mods.join(", ")})` : itemText(i);
  });
  if (more > 0) parts.push(moreItemsText(more));
  return parts.join(", ");
}

const METHOD_LABEL: Record<OrderPayMethod, string> = { cash: "Cash", upi: "UPI", card: "Card" };

export function payMethodLabel(method: string): string {
  return METHOD_LABEL[method as OrderPayMethod] ?? (method ? method[0].toUpperCase() + method.slice(1) : "");
}

/** "UPI", "Cash + UPI" (biggest first, as the API sends them); "" when nothing was paid. */
export function paidByText(payments: OrderHistoryRow["payments"] | null | undefined): string {
  const labels: string[] = [];
  for (const p of payments ?? []) {
    if (moneyUnits(p.amount) === 0) continue;
    const label = payMethodLabel(p.method);
    if (label && !labels.includes(label)) labels.push(label);
  }
  return labels.join(" + ");
}

/** How long since `fromIso`: "under 1 min", "12 min", "2 h", "3 d". */
export function ageText(fromIso: string, now: Date = new Date()): string {
  const mins = Math.floor((now.getTime() - new Date(fromIso).getTime()) / 60000);
  if (!Number.isFinite(mins)) return "";
  if (mins < 1) return "under 1 min";
  if (mins < 60) return `${mins} min`;
  const h = Math.floor(mins / 60);
  if (h < 24) return `${h} h`;
  return `${Math.floor(h / 24)} d`;
}

/** A duration in minutes: "under 1 min", "36 min", "1 h 05 min", "2 h". */
export function minutesText(minutes: number): string {
  if (!Number.isFinite(minutes)) return "—";
  if (minutes < 1) return "under 1 min";
  const total = Math.round(minutes);
  if (total < 60) return `${total} min`;
  const h = Math.floor(total / 60);
  const m = total % 60;
  return m ? `${h} h ${String(m).padStart(2, "0")} min` : `${h} h`;
}

export type OrderTone = "ok" | "warn" | "neutral" | "bad";

/** The state pill: "Paid · UPI", "Paid · Cash + UPI", "Unpaid · 2 h", "Open", "Cancelled". */
export function orderPill(
  row: Pick<OrderHistoryRow, "state" | "payments" | "bill_printed_at">,
  now: Date = new Date(),
): { text: string; tone: OrderTone } {
  switch (row.state) {
    case "paid": {
      const by = paidByText(row.payments);
      return { text: by ? `Paid · ${by}` : "Paid", tone: "ok" };
    }
    case "unpaid": {
      const age = row.bill_printed_at ? ageText(row.bill_printed_at, now) : "";
      return { text: age ? `Unpaid · ${age}` : "Unpaid", tone: "warn" };
    }
    case "cancelled":
      return { text: "Cancelled", tone: "bad" };
    default:
      return { text: "Open", tone: "neutral" };
  }
}

export type OrderTag = { key: string; text: string; tone: Exclude<OrderTone, "ok"> };

/**
 * The insight tags under a card, in the design's order: Done in · Kitchen (amber "slow") ·
 * Discount · N voided · Bill reprinted N× · Bill printed · Sent to kitchen, then cancelled.
 */
export function orderTags(row: OrderHistoryRow): OrderTag[] {
  const tags: OrderTag[] = [];
  if (row.minutes_to_paid !== null && row.minutes_to_paid !== undefined) {
    tags.push({ key: "done", text: `Done in ${minutesText(row.minutes_to_paid)}`, tone: "neutral" });
  }
  if (row.kitchen_minutes !== null && row.kitchen_minutes !== undefined) {
    const text = `Kitchen ${minutesText(row.kitchen_minutes)}`;
    tags.push(
      row.kitchen_slow
        ? { key: "kitchen", text: `${text} · slow`, tone: "warn" }
        : { key: "kitchen", text, tone: "neutral" },
    );
  } else if (row.kitchen_slow) {
    tags.push({ key: "kitchen", text: "Kitchen slow", tone: "warn" });
  }
  if (moneyUnits(row.discount) > 0) {
    tags.push({ key: "discount", text: `Discount ${formatMoney(row.currency_code, row.discount)}`, tone: "warn" });
  }
  // Cancelling voids every line, so on a cancelled card the count only repeats "Cancelled".
  if (row.voided_items > 0 && row.state !== "cancelled") {
    tags.push({
      key: "voided",
      text: `${row.voided_items} ${row.voided_items === 1 ? "item" : "items"} voided`,
      tone: "bad",
    });
  }
  if (row.reprints > 0) {
    tags.push({ key: "reprints", text: `Bill reprinted ${row.reprints}×`, tone: "neutral" });
  }
  if (row.state === "open" && row.bill_printed_at) {
    tags.push({ key: "printed", text: "Bill printed", tone: "neutral" });
  }
  if (row.state === "cancelled" && row.sent_to_kitchen) {
    tags.push({ key: "sent", text: "Sent to kitchen, then cancelled", tone: "bad" });
  }
  return tags;
}

/** "12:05 PM → 12:41 PM" (paid time only when paid); with the day first on a multi-day range. */
export function orderTimesText(
  row: Pick<OrderHistoryRow, "state" | "created_at" | "paid_at">,
  multiDay = false,
): string {
  const start = multiDay ? formatDateTime(row.created_at, "—", { year: undefined }) : formatTime(row.created_at);
  return row.state === "paid" && row.paid_at ? `${start} → ${formatTime(row.paid_at)}` : start;
}

/** "ORD-0412 · Rahul · 12:05 PM → 12:41 PM" (number left out when it already is the title). */
export function orderSubLine(
  row: Pick<OrderHistoryRow, "number" | "taken_by" | "state" | "created_at" | "paid_at">,
  place: string,
  multiDay = false,
): string {
  const parts: string[] = [];
  if (row.number && row.number !== place) parts.push(row.number);
  const waiter = staffRefName(row.taken_by);
  if (waiter) parts.push(waiter);
  parts.push(orderTimesText(row, multiDay));
  return parts.join(" · ");
}

/** Bills & refunds opened on this order's bill, or null (no bill: the card is not a link). */
export function orderBillHref(row: Pick<OrderHistoryRow, "bill">): string | null {
  return row.bill?.id ? `/admin/bills?bill=${encodeURIComponent(row.bill.id)}` : null;
}

/** Muted note on a card with no bill. */
export function noBillText(row: Pick<OrderHistoryRow, "bill" | "state">): string | null {
  if (row.bill) return null;
  return row.state === "cancelled" ? "No bill (cancelled)" : "No bill yet";
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Bills & refunds `?bill=<uuid>` deep link: the id when it looks like one, else null. */
export function billIdFromParam(value: string | null | undefined): string | null {
  const v = (value ?? "").trim();
  return UUID_RE.test(v) ? v : null;
}

/** "64 orders" / "Showing 60 of 64 orders". */
export function ordersCountText(shown: number, count: number): string {
  const noun = count === 1 ? "order" : "orders";
  return shown < count ? `Showing ${shown} of ${count} ${noun}` : `${count} ${noun}`;
}

export type SummaryTile = { key: string; label: string; value: string; hint?: string };

/** The strip above the cards: Paid (N orders) · Average bill · Usual time to pay · Usual kitchen time. */
export function summaryTiles(summary: OrdersSummary | null, fallbackCurrency = "INR"): SummaryTile[] {
  const cur = summary?.currency_code || fallbackCurrency;
  const paidOrders = summary?.paid_orders ?? 0;
  return [
    {
      key: "paid",
      label: "Paid",
      value: summary ? formatMoney(cur, summary.paid_total) : "—",
      hint: summary ? `${paidOrders} ${paidOrders === 1 ? "order" : "orders"}` : undefined,
    },
    {
      key: "average",
      label: "Average bill",
      value: summary?.average_bill ? formatMoney(cur, summary.average_bill) : "—",
    },
    {
      key: "to-pay",
      label: "Usual time to pay",
      value:
        summary?.usual_minutes_to_paid !== null && summary?.usual_minutes_to_paid !== undefined
          ? minutesText(summary.usual_minutes_to_paid)
          : "—",
    },
    {
      key: "kitchen",
      label: "Usual kitchen time",
      value:
        summary?.usual_kitchen_minutes !== null && summary?.usual_kitchen_minutes !== undefined
          ? minutesText(summary.usual_kitchen_minutes)
          : "—",
    },
  ];
}

/** `GET /staff/` row (staff.md): only owner / manager may call it, so Admin only. */
export type OrdersStaffOption = { id: string; username: string; role: string; is_active: boolean };

/** Waiter filter options: everyone who can take an order (kitchen accounts never do). */
export function ordersWaiterOptions(staff: readonly OrdersStaffOption[]): OrdersStaffOption[] {
  return staff.filter((u) => u.role !== "kitchen" && u.username);
}

export type OrdersTab = "all" | "open";

/** `?tab=open` → Open now; anything else → All orders. */
export function ordersTabFromSearch(search: string): OrdersTab {
  return new URLSearchParams(search).get("tab") === "open" ? "open" : "all";
}

/** The page URL for a tab (other query params kept). */
export function ordersTabHref(tab: OrdersTab, search = ""): string {
  const q = new URLSearchParams(search);
  if (tab === "open") q.set("tab", "open");
  else q.delete("tab");
  const s = q.toString();
  return s ? `/admin/orders?${s}` : "/admin/orders";
}
