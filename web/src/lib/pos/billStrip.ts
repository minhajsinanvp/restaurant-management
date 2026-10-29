/**
 * Billing screen's **bill strip** (quick-bill.md § Bill strip): Counter, the open takeaways and
 * every table in one row above the menu, so a tap switches the bill on the right without going
 * through the Floor. Built from `GET /orders/?active=1` and `GET /tables/floor/` (liveFloor.ts).
 *
 * A busy chip shows what the order still owes — `GET /orders/totals/`: its unbilled items priced
 * by the server's bill code plus what is due on its open bills — and how long it has been open.
 * No totals yet (loading, older API) → the item count, as before.
 */
import { formatCurrency, moneyUnits, unitsToMoney } from "@/lib/money";

import { isLateBill } from "./billAge";
import type { OrderTotal } from "./liveFloor";
import { openTicketItems, orderHasItems } from "./openTickets";
import { shownToken } from "./tokens";
import type { FloorRow, Order } from "./types";

/** Statuses `GET /orders/?active=1` may still return that are not open any more. */
const CLOSED = new Set(["billed", "cancelled", "merged"]);

export type StripKind = "free" | "busy" | "reserved" | "blocked";

export type StripTable = {
  id: string;
  code: string;
  kind: StripKind;
  /** The open order to show (also on a joined table); null when the table is free. */
  orderId: string | null;
  /** Second line: "Free · 4", "3 items", "With T4", "Reserved", "Blocked". */
  sub: string;
  /** "12m", "1h 5m"; "" when nothing is open. */
  age: string;
  late: boolean;
  /** The guest holds a printed bill, not paid yet (red chip). */
  printed: boolean;
  /** Screen-reader name: "T4, 3 items, open 25 minutes, late". */
  label: string;
};

export type StripTakeaway = {
  orderId: string;
  /** "#21" when the shop uses tokens, else the order number. */
  code: string;
  sub: string;
  age: string;
  late: boolean;
  printed: boolean;
  label: string;
};

/**
 * "₹724" (whole rupees lose ".00") per order that still owes money: unbilled + due on its open
 * bills. Orders that owe nothing are left out (the chip then shows its item count).
 */
export function stripAmounts(totals: readonly OrderTotal[] | null | undefined): Map<string, string> {
  const out = new Map<string, string>();
  for (const t of totals ?? []) {
    const units = moneyUnits(t.unbilled_total) + moneyUnits(t.bill_due);
    if (units <= 0) continue;
    out.set(t.order_id, formatCurrency(unitsToMoney(units), t.currency_code).replace(/\.00(?!\d)/, ""));
  }
  return out;
}

/** Orders whose open bill the guest already holds (printed, not paid): the red chips. */
export function stripPrinted(totals: readonly OrderTotal[] | null | undefined): Set<string> {
  return new Set((totals ?? []).filter((t) => t.bill_printed).map((t) => t.order_id));
}

/** "now", "4m", "1h 5m", "3d" since `createdAt`; "" when unknown (older API). */
export function shortAge(createdAt: string | null | undefined, now: number): string {
  if (!createdAt) return "";
  const ms = now - new Date(createdAt).getTime();
  if (!Number.isFinite(ms)) return "";
  if (ms < 60_000) return "now";
  const min = Math.floor(ms / 60_000);
  if (min < 60) return `${min}m`;
  if (min < 24 * 60) return `${Math.floor(min / 60)}h ${min % 60}m`;
  return `${Math.floor(min / (24 * 60))}d`;
}

function spokenAge(age: string): string {
  if (!age) return "";
  if (age === "now") return "just opened";
  return `open ${age.replace(/(\d+)h/, "$1 hours").replace(/(\d+)m/, "$1 minutes").replace(/(\d+)d/, "$1 days")}`;
}

function late(order: Order | undefined, now: number): boolean {
  return !!order?.created_at && isLateBill(order.created_at, now);
}

/**
 * Takeaways still open (no table), oldest token first so the late ones lead. A takeaway with no
 * items is left out (quick-bill.md § Leaving an empty bill) unless it is `active`, the bill on
 * the right now.
 */
export function stripTakeaways(
  orders: readonly Order[],
  now: number,
  amounts: ReadonlyMap<string, string> = new Map(),
  printed: ReadonlySet<string> = new Set(),
  active?: string,
): StripTakeaway[] {
  return orders
    .filter((o) => !o.table && !CLOSED.has(o.status) && (orderHasItems(o) || o.id === active))
    .sort((a, b) => {
      const ta = shownToken(a);
      const tb = shownToken(b);
      if (ta !== null && tb !== null && ta !== tb) return ta - tb;
      return (a.created_at ?? "").localeCompare(b.created_at ?? "");
    })
    .map((o) => {
      const token = shownToken(o);
      const code = token === null ? o.number : `#${token}`;
      const sub = amounts.get(o.id) ?? openTicketItems(o);
      const age = shortAge(o.created_at, now);
      const isLate = late(o, now);
      const isPrinted = printed.has(o.id);
      const label = [
        token === null ? `Takeaway ${o.number}` : `Token ${token}`,
        sub,
        isPrinted ? "bill printed, not paid" : "",
        spokenAge(age),
        isLate ? "late" : "",
      ]
        .filter(Boolean)
        .join(", ");
      return { orderId: o.id, code, sub, age, late: isLate, printed: isPrinted, label };
    });
}

/**
 * Every table in floor order, with what its open order owes (else its items) and its age. A table
 * whose order has no items yet looks free (no age, never late) unless that order is `active`;
 * a tap still opens that order (`orderId`), so no second order is made on it.
 */
export function stripTables(
  rows: readonly FloorRow[],
  orders: readonly Order[],
  now: number,
  amounts: ReadonlyMap<string, string> = new Map(),
  printed: ReadonlySet<string> = new Set(),
  active?: string,
): StripTable[] {
  const byId = new Map(orders.map((o) => [o.id, o]));
  return rows.map((row) => {
    const t = row.table;
    const order = row.current_order_id ? byId.get(row.current_order_id) : undefined;
    const empty = !!order && !row.is_linked && !orderHasItems(order) && order.id !== active;
    let kind: StripKind;
    let sub: string;
    if (empty) {
      kind = "free";
      sub = t.capacity ? `Free · ${t.capacity}` : "Free";
    } else if (row.current_order_id) {
      kind = "busy";
      sub =
        row.is_linked && row.joined_with?.length
          ? `With ${row.joined_with[0]}`
          : (amounts.get(row.current_order_id) ?? (order ? openTicketItems(order) : "Open"));
    } else if (t.status === "blocked") {
      kind = "blocked";
      sub = "Blocked";
    } else if (t.status === "reserved") {
      kind = "reserved";
      sub = "Reserved";
    } else if (t.status === "occupied") {
      // Occupied without an order id (older API): still busy, nothing to open from here.
      kind = "busy";
      sub = "In use";
    } else {
      kind = "free";
      sub = t.capacity ? `Free · ${t.capacity}` : "Free";
    }
    const age = kind === "busy" ? shortAge(order?.created_at, now) : "";
    const isLate = kind === "busy" && late(order, now);
    const isPrinted = kind === "busy" && !!row.current_order_id && printed.has(row.current_order_id);
    const label = [t.code, sub, isPrinted ? "bill printed, not paid" : "", spokenAge(age), isLate ? "late" : ""]
      .filter(Boolean)
      .join(", ");
    return {
      id: t.id,
      code: t.code,
      kind,
      orderId: row.current_order_id,
      sub,
      age,
      late: isLate,
      printed: isPrinted,
      label,
    };
  });
}
