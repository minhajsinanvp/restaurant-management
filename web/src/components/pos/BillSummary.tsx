"use client";

import type { Invoice } from "@/lib/pos/types";
import { formatCurrency } from "@/lib/receipt";

/** "5.00" → "5" */
function pct(v: string | null | undefined): string {
  const n = Number(v ?? 0);
  return Number.isFinite(n) ? String(Math.round(n * 100) / 100) : "0";
}

/**
 * Bill totals on the POS ticket/pay panel — server values only (billing.md § Tax maths),
 * so the amount collected always equals the printed grand total.
 */
export function BillSummary({
  invoice,
  amountPaid,
  amountDue,
}: {
  invoice: Invoice;
  /** Ticket-computed values (include optimistic / queued payments). */
  amountPaid: number;
  amountDue: number;
}) {
  const currency = invoice.currency_code || "INR";
  const money = (v: string | number | null | undefined) => formatCurrency(v, currency);
  const discount = Number(invoice.discount_amount || 0);
  const service = Number(invoice.service_charge_amount || 0);
  const tax = Number(invoice.tax_amount || 0);
  const igst = Number(invoice.igst_amount || 0);
  const roundOff = Number(invoice.round_off || 0);
  const paid = amountPaid;
  const due = amountDue;
  const isBos = invoice.document_type === "bill_of_supply";

  return (
    <ul className="lines" style={{ marginTop: "0.45rem" }}>
      <li>
        <span className="muted">Sub total</span>
        <span>{money(invoice.subtotal)}</span>
      </li>
      {discount > 0 ? (
        <li>
          <span className="muted">
            Discount{invoice.discount_reason ? ` · ${invoice.discount_reason}` : ""}
          </span>
          <span>−{money(discount)}</span>
        </li>
      ) : null}
      {service > 0 ? (
        <li>
          <span className="muted">{invoice.service_charge_label || "Service charge (voluntary)"}</span>
          <span>+{money(service)}</span>
        </li>
      ) : null}
      {!isBos && (discount > 0 || service > 0) ? (
        <li>
          <span className="muted">Taxable value</span>
          <span>{money(invoice.taxable_value ?? invoice.subtotal)}</span>
        </li>
      ) : null}
      {tax > 0 && igst > 0 ? (
        <li>
          <span className="muted">IGST{invoice.gst_rate_percent ? ` (${pct(invoice.gst_rate_percent)}%)` : ""}</span>
          <span>+{money(igst)}</span>
        </li>
      ) : null}
      {tax > 0 && igst === 0 && invoice.cgst_amount != null ? (
        <>
          <li>
            <span className="muted">
              CGST{invoice.cgst_rate_percent != null ? ` (${pct(invoice.cgst_rate_percent)}%)` : ""}
            </span>
            <span>+{money(invoice.cgst_amount)}</span>
          </li>
          <li>
            <span className="muted">
              SGST{invoice.sgst_rate_percent != null ? ` (${pct(invoice.sgst_rate_percent)}%)` : ""}
            </span>
            <span>+{money(invoice.sgst_amount)}</span>
          </li>
        </>
      ) : null}
      {tax > 0 && igst === 0 && invoice.cgst_amount == null ? (
        <li>
          <span className="muted">Tax</span>
          <span>+{money(tax)}</span>
        </li>
      ) : null}
      {isBos ? (
        <li>
          <span className="muted">Bill of supply — no GST charged</span>
          <span />
        </li>
      ) : null}
      {roundOff !== 0 ? (
        <li>
          <span className="muted">Round off</span>
          <span>
            {roundOff > 0 ? "+" : "−"}
            {money(Math.abs(roundOff))}
          </span>
        </li>
      ) : null}
      <li>
        <span>
          <strong>Grand total</strong>
        </span>
        <strong>{money(invoice.total)}</strong>
      </li>
      <li>
        <span className="muted">Paid</span>
        <span>{money(paid)}</span>
      </li>
      <li>
        <span>
          <strong>Due</strong>
        </span>
        <strong>{money(due)}</strong>
      </li>
    </ul>
  );
}
