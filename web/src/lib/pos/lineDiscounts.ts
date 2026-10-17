/**
 * Complimentary (NC) and item discounts — pure helpers for the POS (contract:
 * docs/v2/types/line-discounts.md). No React, no network: the sheet, ticket row, bill
 * summary and receipt build on these, and tests/unit/lineDiscounts.test.ts covers them.
 *
 * Money stays in decimal strings and goes through `lib/money.ts` (exact units), so a
 * preview never drifts from what the server stores. The server is the source of truth for
 * `discount_amount`; the preview only mirrors its maths while the cashier is choosing.
 */

import type { ApprovalAction } from "@/lib/managerApproval";
import { moneyUnits, multiplyMoney, unitsToMoney } from "@/lib/money";

import type { LineDiscountFields, LineDiscountType } from "./types";

export type { LineDiscountFields, LineDiscountType };

/** The kinds the sheet offers (tabs NC · % · ₹). */
export type LineDiscountKind = Exclude<LineDiscountType, "none">;

export const LINE_DISCOUNT_KINDS: readonly LineDiscountKind[] = ["nc", "percent", "fixed"];

/** Shown instead of the sheet's actions while offline (approval can't be queued). */
export const LINE_DISCOUNT_OFFLINE_MESSAGE = "Discounts need a connection. Reconnect and try again.";

/** Server minimum for `reason` unless the type is `none`. */
export const LINE_DISCOUNT_REASON_MIN = 3;

/** A line's adjustment with defaults filled in. */
export type LineDiscount = {
  type: LineDiscountType;
  /** "0" for none, "100" for nc, else the percent / money the cashier set. */
  value: string;
  reason: string;
  /** Money off the whole line ("0.00" for none). */
  amount: string;
};

type LineMoney = { quantity: string; unit_price: string };

const KNOWN: ReadonlySet<string> = new Set(["none", "percent", "fixed", "nc"]);

/** 1/10 000 units per cent (lib/money works in units of 1/10 000). */
const UNITS_PER_CENT = 100;
/** 100 % in money units (percent values are parsed with `moneyUnits` too). */
const HUNDRED_PERCENT_UNITS = moneyUnits("100");

function isKnownType(t: unknown): t is LineDiscountType {
  return typeof t === "string" && KNOWN.has(t);
}

/** "10.00" → "10", "12.50" → "12.5" (for labels and the input). */
export function trimNumber(value: string | number | null | undefined): string {
  const units = moneyUnits(value ?? "0");
  return unitsToMoney(units, 0);
}

/** qty × unit_price, exact. POS quantities are whole (1–99); a fractional one still works. */
export function lineGross(line: LineMoney): string {
  const q = Number(line.quantity) || 0;
  if (Number.isInteger(q)) return multiplyMoney(line.unit_price, q);
  return unitsToMoney(Math.round(moneyUnits(line.unit_price) * q));
}

/**
 * Money off a line of value `gross` for this adjustment, mirroring the server:
 * percent = gross × v / 100 rounded half-up to the paisa; fixed = v capped at the line;
 * nc = the whole line; none = 0. Never negative, never more than the line.
 */
export function previewLineDiscount(
  gross: string,
  type: LineDiscountType,
  value: string | number | null | undefined,
): { amount: string; net: string } {
  const grossUnits = Math.max(0, moneyUnits(gross));
  let off = 0;
  if (type === "nc") {
    off = grossUnits;
  } else if (type === "percent") {
    const pct = Math.min(Math.max(0, moneyUnits(value ?? "0")), HUNDRED_PERCENT_UNITS);
    // Integer maths in paise: cents × pct-units / (100 % × 10 000). Exact below ~₹90 crore a line.
    const cents = Math.round(grossUnits / UNITS_PER_CENT);
    const product = cents * pct;
    const divisor = HUNDRED_PERCENT_UNITS;
    const rem = product % divisor;
    let offCents = (product - rem) / divisor;
    if (rem * 2 >= divisor) offCents += 1;
    off = Math.min(offCents * UNITS_PER_CENT, grossUnits);
  } else if (type === "fixed") {
    off = Math.min(Math.max(0, moneyUnits(value ?? "0")), grossUnits);
  }
  return { amount: unitsToMoney(off), net: unitsToMoney(grossUnits - off) };
}

/** The line's adjustment with safe defaults (older API / unknown type → none). */
export function lineDiscountOf(line: LineDiscountFields & Partial<LineMoney>): LineDiscount {
  const type = isKnownType(line.discount_type) ? line.discount_type : "none";
  if (type === "none") return { type, value: "0", reason: "", amount: "0.00" };
  const value = type === "nc" ? "100" : String(line.discount_value ?? "0");
  let amount: string;
  if (line.discount_amount != null && line.discount_amount !== "") {
    amount = unitsToMoney(Math.max(0, moneyUnits(line.discount_amount)));
  } else if (line.quantity != null && line.unit_price != null) {
    // Server field missing (shouldn't happen): fall back to the same maths.
    amount = previewLineDiscount(lineGross(line as LineMoney), type, value).amount;
  } else {
    amount = "0.00";
  }
  return { type, value, reason: line.discount_reason || "", amount };
}

export function hasLineDiscount(line: LineDiscountFields): boolean {
  return isKnownType(line.discount_type) && line.discount_type !== "none";
}

export function isComplimentary(line: LineDiscountFields): boolean {
  return line.discount_type === "nc";
}

/** What the line costs after its adjustment (gross − discount_amount, never below 0). */
export function lineNet(line: LineDiscountFields & LineMoney): string {
  const gross = moneyUnits(lineGross(line));
  const off = Math.min(moneyUnits(lineDiscountOf(line).amount), Math.max(0, gross));
  return unitsToMoney(gross - off);
}

export type AdjustmentTotals = {
  /** Σ qty × unit_price. */
  gross: string;
  /** Σ percent / fixed discount_amount. */
  itemDiscount: string;
  /** Σ nc discount_amount. */
  noCharge: string;
  /** gross − itemDiscount − noCharge. */
  net: string;
  ncLines: number;
};

/** Ticket totals over non-void lines (the ticket "Subtotal" is `net`). */
export function adjustmentTotals(
  lines: ReadonlyArray<LineDiscountFields & LineMoney & { status?: string }>,
): AdjustmentTotals {
  let gross = 0;
  let item = 0;
  let nc = 0;
  let ncLines = 0;
  for (const line of lines) {
    if (line.status === "void") continue;
    const g = moneyUnits(lineGross(line));
    const d = lineDiscountOf(line);
    const off = Math.min(moneyUnits(d.amount), Math.max(0, g));
    gross += g;
    if (d.type === "nc") {
      nc += off;
      ncLines += 1;
    } else if (d.type !== "none") {
      item += off;
    }
  }
  return {
    gross: unitsToMoney(gross),
    itemDiscount: unitsToMoney(item),
    noCharge: unitsToMoney(nc),
    net: unitsToMoney(gross - item - nc),
    ncLines,
  };
}

/**
 * Does going from `before` to `after` need a manager PIN? Mirrors the server rule:
 * turning an adjustment on, switching kind, or raising the value → yes; removing,
 * lowering within the same kind, or a reason-only edit → no. (Owners / managers
 * self-approve; this only drives the "manager PIN" hint — the server decides.)
 */
export function lineDiscountNeedsApproval(
  before: { type: LineDiscountType; value?: string | number | null },
  after: { type: LineDiscountType; value?: string | number | null },
): boolean {
  if (after.type === "none") return false;
  if (before.type === "none") return true;
  if (before.type !== after.type) return true;
  if (after.type === "nc") return false;
  return moneyUnits(after.value ?? "0") > moneyUnits(before.value ?? "0");
}

const NUMBER_RE = /^\d+(\.\d{1,2})?$/;

/** Problem with the value alone (percent 0 < v ≤ 100, money > 0, ≤ 2 decimals), or null. nc / none ignore it. */
export function lineDiscountValueError(type: LineDiscountType, raw: string): string | null {
  const value = raw.trim();
  if (type === "percent") {
    if (!value) return "Enter the percent off.";
    if (!NUMBER_RE.test(value)) return "Enter a percent like 10 or 12.5.";
    const units = moneyUnits(value);
    if (units <= 0 || units > HUNDRED_PERCENT_UNITS) return "Percent must be more than 0 and at most 100.";
  } else if (type === "fixed") {
    if (!value) return "Enter the amount off.";
    if (!NUMBER_RE.test(value)) return "Enter an amount like 20 or 20.50.";
    if (moneyUnits(value) <= 0) return "Amount must be more than 0.";
  }
  return null;
}

/**
 * Staff-readable reason the request isn't ready, or null when it can be sent.
 * Value first (it is what the tab is about), then the reason (≥ 3 chars unless none).
 */
export function validateLineDiscount(input: {
  type: LineDiscountType;
  value: string;
  reason: string;
}): string | null {
  if (input.type === "none") return null;
  const valueError = lineDiscountValueError(input.type, input.value);
  if (valueError) return valueError;
  if (input.reason.trim().length < LINE_DISCOUNT_REASON_MIN) {
    return `Add a reason (at least ${LINE_DISCOUNT_REASON_MIN} characters).`;
  }
  return null;
}

/** Keep typed input to digits and one dot with at most 2 decimals ("" stays ""). */
export function sanitizeDiscountInput(raw: string): string {
  const cleaned = raw.replace(/[^\d.]/g, "");
  const dot = cleaned.indexOf(".");
  if (dot < 0) return cleaned;
  const whole = cleaned.slice(0, dot) || "0";
  const frac = cleaned.slice(dot + 1).replace(/\./g, "").slice(0, 2);
  return `${whole}.${frac}`;
}

/**
 * Short label on the ticket line / bill: "Complimentary", "−10 %", "−₹20.00" (money via
 * the tenant formatter — fixed shows the money actually taken off, which is capped).
 */
export function lineDiscountLabel(
  d: Pick<LineDiscount, "type" | "value"> & { amount?: string },
  money: (v: string | number | null | undefined) => string,
): string {
  if (d.type === "nc") return "Complimentary";
  if (d.type === "percent") return `−${trimNumber(d.value)} %`;
  if (d.type === "fixed") {
    const off = d.amount != null && moneyUnits(d.amount) > 0 ? d.amount : d.value;
    return `−${money(off)}`;
  }
  return "";
}

/**
 * Receipt / bill row under the line, as the thermal print words it:
 * "Complimentary (Staff meal)", "Discount 10% (Regular customer)", "Discount (Promotion)".
 */
export function receiptDiscountLabel(d: { type: string; value: string; reason?: string }): string {
  const why = d.reason?.trim() ? ` (${d.reason.trim()})` : "";
  if (d.type === "nc") return `Complimentary${why}`;
  if (d.type === "percent") return `Discount ${trimNumber(d.value)}%${why}`;
  return `Discount${why}`;
}

export type LineDiscountRequest = {
  discount_type: LineDiscountType;
  discount_value?: string;
  reason?: string;
};

/** Body for `POST /orders/lines/<id>/discount/` (nc ignores value; none needs no reason). */
export function lineDiscountRequest(
  type: LineDiscountType,
  value: string,
  reason: string,
): LineDiscountRequest {
  if (type === "none") return { discount_type: "none" };
  if (type === "nc") return { discount_type: "nc", reason: reason.trim() };
  return { discount_type: type, discount_value: trimNumber(value.trim()), reason: reason.trim() };
}

/**
 * Manager-approval action + binding for a line change (manager-approval.md): nc →
 * `no_charge`; percent / fixed → `discount` with `amount` = value and its unit. Removing
 * needs no PIN; it keeps the old kind's action in case an older server still asks.
 */
export function lineDiscountApproval(
  lineId: string,
  type: LineDiscountType,
  value: string,
  previous: LineDiscountType = "none",
): {
  action: ApprovalAction;
  objectType: "OrderLine";
  objectId: string;
  amount?: string;
  amountUnit?: "money" | "percent";
} {
  const base = { objectType: "OrderLine" as const, objectId: lineId };
  if (type === "nc") return { action: "no_charge", ...base };
  if (type === "percent" || type === "fixed") {
    return {
      action: "discount",
      ...base,
      amount: trimNumber(value.trim()),
      amountUnit: type === "percent" ? "percent" : "money",
    };
  }
  return { action: previous === "nc" ? "no_charge" : "discount", ...base };
}

/** Same request as last time? (Apply stays off until something changes.) */
export function sameLineDiscount(
  a: { type: LineDiscountType; value: string; reason: string },
  b: { type: LineDiscountType; value: string; reason: string },
): boolean {
  if (a.type !== b.type) return false;
  if (a.reason.trim() !== b.reason.trim()) return false;
  if (a.type === "none" || a.type === "nc") return true;
  return moneyUnits(a.value) === moneyUnits(b.value);
}

/**
 * Can the cashier change this line's adjustment? Non-void, the order still active, and
 * the line unbilled or on the open bill (`openInvoiceId`) — never on a closed bill.
 */
export function canAdjustLine(
  line: { status: string; invoice?: string | null },
  ctx: { orderActive: boolean; openInvoiceId: string | null },
): boolean {
  if (!ctx.orderActive || line.status === "void") return false;
  if (!line.invoice) return true;
  return !!ctx.openInvoiceId && line.invoice === ctx.openInvoiceId;
}
