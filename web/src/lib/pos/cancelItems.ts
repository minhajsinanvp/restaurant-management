/**
 * Cancel several sent dishes together (void-line.md § Cancel several dishes together): − / bin on
 * sent rows only marks plates here; one reason and one PIN then cancel them all in one call, and
 * each kitchen gets one CANCEL slip.
 */
import { moneyUnits, unitsToMoney } from "@/lib/money";

import { lineGross } from "./lineDiscounts";
import type { Order } from "./types";

type Line = Order["lines"][number];

/** Plates to cancel per order line id, `of` the quantity the row had when they were marked. */
export type Cuts = Readonly<Record<string, { count: number; of: string }>>;

/** Sent to the kitchen and not on a bill: cancelling needs a reason + manager PIN. */
export function isSentLine(line: Pick<Line, "status" | "invoice">): boolean {
  return line.status !== "pending" && line.status !== "void" && !line.invoice;
}

/** Set a row's cut, kept between 0 and its quantity; 0 drops it. */
export function setCut(cuts: Cuts, line: Pick<Line, "id" | "quantity">, count: number): Cuts {
  const next = { ...cuts };
  // 3 decimals, as the server keeps quantities (2.3 − 1 is not 1.2999999999999998).
  const capped = Math.round(Math.min(Number(line.quantity), Math.max(0, count)) * 1000) / 1000;
  if (capped > 0) next[line.id] = { count: capped, of: String(line.quantity) };
  else delete next[line.id];
  return next;
}

/** The marked rows as the order is now. A row billed, moved, voided or with another quantity than
 * when it was marked drops out: that cancel may already have gone through (a lost reply), and it
 * must never be sent again on its own. */
export function cutRows(lines: readonly Line[], cuts: Cuts): { line: Line; count: number }[] {
  return lines
    .filter((l) => cuts[l.id] && isSentLine(l) && Number(l.quantity) === Number(cuts[l.id].of))
    .map((line) => ({ line, count: cuts[line.id].count }));
}

/** "2 × Chicken Curry, 1 × Tea" */
export function cutText(rows: readonly { line: Line; count: number }[]): string {
  return rows.map((r) => `${r.count} × ${r.line.name_snapshot}`).join(", ");
}

/** Value of the plates at menu price: what the manager approval is bound to (server sums the same). */
export function cutValue(rows: readonly { line: Line; count: number }[]): string {
  return unitsToMoney(
    rows.reduce((sum, r) => {
      const cents = moneyUnits("0.01");
      return sum + Math.round(moneyUnits(lineGross({ ...r.line, quantity: String(r.count) })) / cents) * cents;
    }, 0),
  );
}

/** Body of `POST /orders/<id>/cancel-items/`; `of` = the quantity on screen (409 when it changed). */
export function cancelItemsBody(rows: readonly { line: Line; count: number }[], reason: string) {
  return {
    lines: rows.map((r) => ({ line_id: r.line.id, quantity: String(r.count), of: String(r.line.quantity) })),
    reason: reason.trim(),
  };
}
