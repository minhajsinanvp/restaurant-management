/**
 * Table bill panel (quick-bill.md § Table bill panel): what the bill would be right now, before
 * it is opened — `GET /orders/<id>/bill-preview/`, priced by the server's bill code, so the
 * Total shown is the Total the guest gets. Pure helpers for the rows, plus the call.
 */
import { moneyUnits } from "@/lib/money";

import { api } from "./api";
import type { BillPreview } from "./openOrders";
import type { OrderLine } from "./types";

export type { BillPreview };

/** The unbilled lines' bill, or null (nothing left to bill / closed order). */
export function fetchBillPreview(orderId: string): Promise<BillPreview | null> {
  return api<BillPreview | null>(`/orders/${orderId}/bill-preview/`);
}

/**
 * What the preview depends on: the unbilled, non-void lines (id, qty, unit price, adjustment,
 * parcel) — a change to any of them needs a new preview; a kitchen status change does not.
 */
export function billPreviewKey(
  lines: readonly Pick<OrderLine, "id" | "quantity" | "unit_price" | "status" | "invoice" | "discount_type" | "discount_value">[],
  parcel: boolean,
): string {
  const parts = lines
    .filter((l) => l.status !== "void" && !l.invoice)
    .map((l) => `${l.id}:${l.quantity}:${l.unit_price}:${l.discount_type ?? ""}:${l.discount_value ?? ""}`);
  return `${parcel ? "p" : "d"}|${parts.join(",")}`;
}

export type PreviewRow = { key: string; label: string; amount: string; sign: "" | "−" | "+" };

/**
 * Rows between the items and the Total, in bill order (billing.md § Tax maths): sub total,
 * item discounts, complimentary, service charge, packing, GST, round off. Zero rows are left out
 * except the sub total. `taxLabel` is "GST" or "GST (included)" (then it adds nothing).
 */
export function billPreviewRows(preview: BillPreview, taxLabel: string): PreviewRow[] {
  const rows: PreviewRow[] = [{ key: "subtotal", label: "Subtotal", amount: preview.subtotal, sign: "" }];
  const add = (key: string, label: string, amount: string | undefined, sign: PreviewRow["sign"]) => {
    if (amount != null && moneyUnits(amount) !== 0) rows.push({ key, label, amount, sign });
  };
  add("items", "Item discounts", preview.line_discount_amount, "−");
  add("nc", "Complimentary", preview.no_charge_amount, "−");
  add("service", "Service charge", preview.service_charge_amount, "+");
  add("packing", "Packing", preview.packing_charge_amount, "+");
  add("tax", taxLabel, preview.tax_amount, taxLabel.includes("included") ? "" : "+");
  if (moneyUnits(preview.round_off) !== 0) {
    rows.push({
      key: "round",
      label: "Round off",
      amount: preview.round_off.replace(/^-/, ""),
      sign: moneyUnits(preview.round_off) < 0 ? "−" : "+",
    });
  }
  return rows;
}
