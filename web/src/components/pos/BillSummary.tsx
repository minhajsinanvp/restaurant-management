"use client";

import type { AdjustmentTotals } from "@/lib/pos/lineDiscounts";
import { hasPacking, invoicePacking } from "@/lib/pos/packing";
import type { Invoice } from "@/lib/pos/types";
import { addMoney, formatCurrency, moneyUnits } from "@/lib/money";

/** "5.00" → "5" */
function pct(v: string | null | undefined): string {
  const n = Number(v ?? 0);
  return Number.isFinite(n) ? String(Math.round(n * 100) / 100) : "0";
}

/**
 * Bill totals on the POS ticket/pay panel — server values only (billing.md § Tax maths),
 * so the amount collected always equals the printed grand total. `compact`: the open bill
 * drawn like Counter's slip (quick-bill.md § Edit items on a printed bill) — Subtotal only
 * with something taken off or added, one GST row, Total; Paid / Due once something is paid.
 */
export function BillSummary({
  invoice,
  amountPaid,
  amountDue,
  compact = false,
}: {
  invoice: Invoice;
  /** Ticket-computed values (include optimistic / queued payments). */
  amountPaid: number;
  amountDue: number;
  compact?: boolean;
}) {
  const currency = invoice.currency_code || "INR";
  const money = (v: string | number | null | undefined) => formatCurrency(v, currency);
  const itemDiscount = Number(invoice.line_discount_amount || 0);
  const noCharge = Number(invoice.no_charge_amount || 0);
  const discount = Number(invoice.discount_amount || 0);
  const service = Number(invoice.service_charge_amount || 0);
  // Parcel bills: packing is added after discounts and service charge (packing-charge.md).
  const packing = invoicePacking(invoice);
  const tax = Number(invoice.tax_amount || 0);
  const igst = Number(invoice.igst_amount || 0);
  const roundOff = Number(invoice.round_off || 0);
  const paid = amountPaid;
  const due = amountDue;
  const isBos = invoice.document_type === "bill_of_supply";
  // tax-profile.md: GST is already inside the prices, so its rows say "incl." and add nothing.
  const inclusive = invoice.prices_include_tax === true && !isBos;
  const plus = inclusive ? "" : "+";
  const incl = inclusive ? "Incl. " : "";

  if (compact) {
    const adjusted = itemDiscount > 0 || noCharge > 0 || discount > 0 || service > 0;
    return (
      <dl className="qr-totals">
        {invoice.is_no_charge ? (
          <div>
            <dt>Complimentary — no charge</dt>
            <dd />
          </div>
        ) : null}
        {adjusted ? (
          <div>
            <dt>Subtotal</dt>
            <dd>{money(invoice.subtotal)}</dd>
          </div>
        ) : null}
        {itemDiscount > 0 ? (
          <div className="qr-totals__discount">
            <dt>Item discounts</dt>
            <dd>−{money(itemDiscount)}</dd>
          </div>
        ) : null}
        {noCharge > 0 ? (
          <div className="qr-totals__discount">
            <dt>Complimentary</dt>
            <dd>−{money(noCharge)}</dd>
          </div>
        ) : null}
        {discount > 0 ? (
          <div className="qr-totals__discount">
            <dt>Discount{invoice.discount_reason ? ` · ${invoice.discount_reason}` : ""}</dt>
            <dd>−{money(discount)}</dd>
          </div>
        ) : null}
        {service > 0 ? (
          <div>
            <dt>{invoice.service_charge_label || "Service charge"}</dt>
            <dd>{money(service)}</dd>
          </div>
        ) : null}
        {hasPacking(packing) ? (
          <div>
            <dt>Packing</dt>
            <dd>{money(packing)}</dd>
          </div>
        ) : null}
        {tax > 0 ? (
          <div>
            <dt>{inclusive ? "GST (included)" : "GST"}</dt>
            <dd>{money(tax)}</dd>
          </div>
        ) : null}
        {roundOff !== 0 ? (
          <div>
            <dt>Round off</dt>
            <dd>{money(roundOff)}</dd>
          </div>
        ) : null}
        <div className="qr-totals__grand">
          <dt>Total</dt>
          <dd>{money(invoice.total)}</dd>
        </div>
        {paid > 0 ? (
          <>
            <div>
              <dt>Paid</dt>
              <dd>{money(paid)}</dd>
            </div>
            <div className="qr-totals__grand">
              <dt>Due</dt>
              <dd>{money(due)}</dd>
            </div>
          </>
        ) : null}
      </dl>
    );
  }

  return (
    <ul className="lines" style={{ marginTop: "0.45rem" }}>
      {invoice.is_no_charge ? (
        <li className="bill-nc-row">
          <strong>Complimentary — no charge</strong>
          <span />
        </li>
      ) : null}
      <li>
        <span className="muted">{inclusive ? "Sub total (incl. GST)" : "Sub total"}</span>
        <span>{money(invoice.subtotal)}</span>
      </li>
      {/* Item adjustments come before the bill discount (line-discounts.md § Bill math). */}
      {itemDiscount > 0 ? (
        <li>
          <span className="muted">Item discounts</span>
          <span>−{money(itemDiscount)}</span>
        </li>
      ) : null}
      {noCharge > 0 ? (
        <li>
          <span className="muted">Complimentary</span>
          <span>−{money(noCharge)}</span>
        </li>
      ) : null}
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
      {hasPacking(packing) ? (
        <li>
          <span className="muted">Packing charge</span>
          <span>+{money(packing)}</span>
        </li>
      ) : null}
      {!isBos && !inclusive && (discount > 0 || service > 0 || itemDiscount > 0 || noCharge > 0 || hasPacking(packing)) ? (
        <li>
          <span className="muted">Taxable value</span>
          <span>{money(invoice.taxable_value ?? invoice.subtotal)}</span>
        </li>
      ) : null}
      {tax > 0 && igst > 0 ? (
        <li>
          <span className="muted">
            {incl}IGST{invoice.gst_rate_percent ? ` (${pct(invoice.gst_rate_percent)}%)` : ""}
          </span>
          <span>
            {plus}
            {money(igst)}
          </span>
        </li>
      ) : null}
      {tax > 0 && igst === 0 && invoice.cgst_amount != null ? (
        <>
          <li>
            <span className="muted">
              {incl}CGST{invoice.cgst_rate_percent != null ? ` (${pct(invoice.cgst_rate_percent)}%)` : ""}
            </span>
            <span>
              {plus}
              {money(invoice.cgst_amount)}
            </span>
          </li>
          <li>
            <span className="muted">
              {incl}SGST{invoice.sgst_rate_percent != null ? ` (${pct(invoice.sgst_rate_percent)}%)` : ""}
            </span>
            <span>
              {plus}
              {money(invoice.sgst_amount)}
            </span>
          </li>
        </>
      ) : null}
      {tax > 0 && igst === 0 && invoice.cgst_amount == null ? (
        <li>
          <span className="muted">{inclusive ? "Incl. tax" : "Tax"}</span>
          <span>
            {plus}
            {money(tax)}
          </span>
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

/**
 * Ticket subtotal before a bill exists: the net of every non-void line (item discounts and
 * complimentary lines already taken off) plus the packing preview on a parcel ticket. With
 * adjustments or packing it shows Items / Item discounts / Complimentary / Packing charge rows
 * above it, so the cashier sees what was given away and what was added.
 */
export function TicketSubtotal({
  totals,
  money,
  packing = "0.00",
}: {
  totals: AdjustmentTotals;
  money: (v: string | number | null | undefined) => string;
  /** Packing preview (`previewTicketPacking`); "0.00" when not a parcel / shop has it off. */
  packing?: string;
}) {
  const item = moneyUnits(totals.itemDiscount);
  const nc = moneyUnits(totals.noCharge);
  const packed = hasPacking(packing);
  return (
    <div className="ticket-subtotal">
      {item > 0 || nc > 0 || packed ? (
        <ul className="lines ticket-subtotal__rows">
          <li>
            <span className="muted">Items</span>
            <span>{money(totals.gross)}</span>
          </li>
          {item > 0 ? (
            <li>
              <span className="muted">Item discounts</span>
              <span>−{money(totals.itemDiscount)}</span>
            </li>
          ) : null}
          {nc > 0 ? (
            <li>
              <span className="muted">
                Complimentary ({totals.ncLines} item{totals.ncLines === 1 ? "" : "s"})
              </span>
              <span>−{money(totals.noCharge)}</span>
            </li>
          ) : null}
          {packed ? (
            <li>
              <span className="muted">Packing charge</span>
              <span>+{money(packing)}</span>
            </li>
          ) : null}
        </ul>
      ) : null}
      <div className="ticket-subtotal__total">
        <span>Subtotal</span>
        <span>{money(packed ? addMoney(totals.net, packing) : totals.net)}</span>
      </div>
    </div>
  );
}
