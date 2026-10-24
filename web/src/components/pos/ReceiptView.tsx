"use client";

import { Fragment } from "react";

import { QrCode } from "@/components/QrCode";
import { isPricedModifier, lineModifiers } from "@/lib/lineModifiers";
import { formatCurrency } from "@/lib/money";
import { receiptDiscountLabel } from "@/lib/pos/lineDiscounts";
import { hasPacking, invoicePacking } from "@/lib/pos/packing";
import { shownToken } from "@/lib/pos/tokens";
import { formatAmount, type Receipt } from "@/lib/receipt";

import "@/styles/receipt.css";

export type Paper = "58" | "80";

/** "5.00" → "5", "2.50" → "2.5" */
function pct(v: string | null | undefined): string {
  const n = Number(v ?? 0);
  return Number.isFinite(n) ? String(Math.round(n * 100) / 100) : "0";
}

function qty(v: string): string {
  const n = Number(v);
  return Number.isFinite(n) ? String(n) : v;
}

/**
 * Printable GST bill (Tax Invoice / Bill of Supply) rendered ONLY from the server
 * receipt payload (docs/v2/types/receipt.md) — no client-side tax maths.
 */
export function ReceiptView({ receipt: r, paper }: { receipt: Receipt; paper: Paper }) {
  const cur = r.currency_code || "INR";
  const money = (v: string | number | null | undefined) => formatCurrency(v, cur);
  const isBos = r.document_type === "bill_of_supply";
  // tax-profile.md: prices already include GST — the server also sends the legend line.
  const inclusive = r.prices_include_tax === true && !isBos;
  const showIgst = r.inter_state || Number(r.igst_total) > 0;
  const discount = Number(r.discount_amount || 0);
  const itemDiscount = Number(r.line_discount_amount || 0);
  const noCharge = Number(r.no_charge_amount || 0);
  const packing = invoicePacking(r);
  const roundOff = Number(r.round_off || 0);
  const token = shownToken(r);
  // receipt.md § Compact bill (every bill): only the lines the law needs.
  const compact = r.layout === "compact";
  const adjusted = itemDiscount > 0 || noCharge > 0 || discount > 0 || r.service_charge.applied || hasPacking(packing);
  const taxed = !isBos && r.tax_summary.length > 0;
  const manyRates = r.tax_summary.length > 1;
  const mixedRates = new Set(r.lines.map((ln) => ln.tax_rate ?? "")).size > 1;
  const showSac = !compact || Boolean(r.buyer?.gstin); // B2C compact bills need no SAC
  const fssaiInHead = compact && Boolean(r.supplier.fssai_license);
  const showRc = !isBos && !compact;
  const lineSub = (ln: Receipt["lines"][number]) =>
    compact
      ? [
          showSac && ln.hsn_sac_code ? `SAC ${ln.hsn_sac_code}` : "",
          mixedRates && ln.tax_rate != null ? `GST ${pct(ln.tax_rate)}%` : "",
        ]
          .filter(Boolean)
          .join(" · ")
      : `${ln.hsn_sac_code ? `SAC ${ln.hsn_sac_code}` : ""}${ln.tax_rate != null ? ` · GST ${pct(ln.tax_rate)}%` : ""}`;
  const on = (taxable: string) => (manyRates ? ` on ${formatAmount(taxable)}` : "");

  return (
    <article className={`rcpt rcpt-${paper}`} aria-label={r.is_provisional ? r.document_title : `${r.document_title} ${r.invoice_number}`}>
      {r.is_duplicate ? <div className="rcpt-duplicate">DUPLICATE</div> : null}
      {r.status === "void" ? <div className="rcpt-duplicate">VOID</div> : null}

      <header className="rcpt-head">
        <h1>{r.supplier.trade_name}</h1>
        {r.supplier.legal_name && r.supplier.legal_name !== r.supplier.trade_name ? (
          <p>{r.supplier.legal_name}</p>
        ) : null}
        {r.supplier.branch_name ? <p>{r.supplier.branch_name}</p> : null}
        {r.supplier.address_lines.map((ln) => (
          <p key={ln}>{ln}</p>
        ))}
        {r.supplier.state_name && !compact ? (
          <p>
            State: {r.supplier.state_name} ({r.supplier.state_code})
          </p>
        ) : null}
        {r.supplier.phone ? <p>Ph: {r.supplier.phone}</p> : null}
        {r.supplier.gstin ? <p className="rcpt-strong">GSTIN: {r.supplier.gstin}</p> : null}
        {fssaiInHead ? <p>FSSAI: {r.supplier.fssai_license}</p> : null}
      </header>

      {/* Takeaway token (takeaway-tokens.md): the guest keeps the bill to collect the order. */}
      {token !== null ? (
        <div className="rcpt-token">
          <span className="rcpt-token-label">Token</span> <span className="rcpt-token-num">{token}</span>
        </div>
      ) : null}

      <div className="rcpt-title">{r.document_title}</div>
      {r.is_no_charge ? <div className="rcpt-nc">COMPLIMENTARY — NO CHARGE</div> : null}

      <dl className="rcpt-meta">
        {compact && r.is_provisional ? null : (
          <div>
            <dt>Bill No</dt>
            <dd>{r.is_provisional ? "Draft (numbered at payment)" : r.invoice_number}</dd>
          </div>
        )}
        <div>
          <dt>Date</dt>
          <dd>{r.issued_at_local}</dd>
        </div>
        {r.table_label && (!compact || r.at_table) ? (
          <div>
            <dt>Table</dt>
            <dd>{r.table_label}</dd>
          </div>
        ) : null}
        {r.order_number && (!compact || (r.is_provisional && !r.at_table)) ? (
          <div>
            <dt>Order</dt>
            <dd>{r.order_number}</dd>
          </div>
        ) : null}
        {r.place_of_supply ? (
          <div>
            <dt>Place of supply</dt>
            <dd>
              {r.place_of_supply.state_name} ({r.place_of_supply.state_code})
            </dd>
          </div>
        ) : null}
        {r.status === "open" && !compact ? (
          <div>
            <dt>Status</dt>
            <dd>Payment pending</dd>
          </div>
        ) : null}
      </dl>

      {r.buyer ? (
        <section className="rcpt-buyer" aria-label="Billed to">
          <div className="rcpt-strong">Billed to</div>
          {r.buyer.name ? <div>{r.buyer.name}</div> : null}
          {r.buyer.address ? <div>{r.buyer.address}</div> : null}
          {r.buyer.phone ? <div>Ph: {r.buyer.phone}</div> : null}
          {r.buyer.gstin ? <div>GSTIN: {r.buyer.gstin}</div> : null}
        </section>
      ) : null}

      <table className="rcpt-lines">
        <thead>
          <tr>
            <th scope="col">Item</th>
            <th scope="col">Qty</th>
            <th scope="col">Rate</th>
            <th scope="col">Amount</th>
          </tr>
        </thead>
        <tbody>
          {r.lines.map((ln, i) => (
            <Fragment key={`${ln.name}-${i}`}>
              <tr>
                <td>
                  {ln.name}
                  {/* Indented "+ Name" rows; price only when > 0 (already inside Rate). */}
                  {lineModifiers(ln.modifiers).map((m, mi) => (
                    <div key={`${m.name}-${mi}`} className="rcpt-mod">
                      + {m.name}
                      {isPricedModifier(m.price) ? <span className="rcpt-mod-price"> {money(m.price)}</span> : null}
                    </div>
                  ))}
                  {!compact || lineSub(ln) ? <div className="rcpt-sub">{lineSub(ln)}</div> : null}
                </td>
                <td>{qty(ln.quantity)}</td>
                <td>{formatAmount(ln.unit_price)}</td>
                <td>{formatAmount(ln.amount)}</td>
              </tr>
              {/* Item adjustment under the line, e.g. "Complimentary (Staff meal)  −250.00". */}
              {ln.discount ? (
                <tr className="rcpt-adj">
                  <td colSpan={3}>{receiptDiscountLabel(ln.discount)}</td>
                  <td>−{formatAmount(ln.discount.amount)}</td>
                </tr>
              ) : null}
            </Fragment>
          ))}
        </tbody>
      </table>

      <div className="rcpt-totals">
        {!compact || adjusted ? (
          <div>
            <span>{inclusive ? "Sub total (incl. GST)" : "Sub total"}</span>
            <span>{money(r.subtotal)}</span>
          </div>
        ) : null}
        {itemDiscount > 0 ? (
          <div>
            <span>Item discounts</span>
            <span>−{money(r.line_discount_amount)}</span>
          </div>
        ) : null}
        {noCharge > 0 ? (
          <div>
            <span>Complimentary</span>
            <span>−{money(r.no_charge_amount)}</span>
          </div>
        ) : null}
        {discount > 0 ? (
          <div>
            <span>Discount{r.discount_reason ? ` (${r.discount_reason})` : ""}</span>
            <span>−{money(r.discount_amount)}</span>
          </div>
        ) : null}
        {r.service_charge.applied ? (
          <div>
            <span>
              {r.service_charge.label}
              {r.service_charge.type === "percent" ? ` @ ${pct(r.service_charge.value)}%` : ""}
            </span>
            <span>{money(r.service_charge.amount)}</span>
          </div>
        ) : null}
        {/* Parcel bills (packing-charge.md): after service charge, before taxable value. */}
        {hasPacking(packing) ? (
          <div>
            <span>Packing charge</span>
            <span>{money(packing)}</span>
          </div>
        ) : null}
        {!isBos && (!compact || taxed) ? (
          <div>
            <span>Taxable value</span>
            <span>{money(r.taxable_value)}</span>
          </div>
        ) : null}
        {/* Compact: "CGST 2.5%  18.69" rows instead of the GST table, no Total GST row. */}
        {compact && taxed
          ? r.tax_summary.map((row) =>
              showIgst ? (
                <div key={row.rate}>
                  <span>
                    IGST {pct(row.igst_rate || row.rate)}%{on(row.taxable_value)}
                  </span>
                  <span>{money(row.igst_amount)}</span>
                </div>
              ) : (
                <Fragment key={row.rate}>
                  <div>
                    <span>
                      CGST {pct(row.cgst_rate)}%{on(row.taxable_value)}
                    </span>
                    <span>{money(row.cgst_amount)}</span>
                  </div>
                  <div>
                    <span>
                      SGST {pct(row.sgst_rate)}%{on(row.taxable_value)}
                    </span>
                    <span>{money(row.sgst_amount)}</span>
                  </div>
                </Fragment>
              ),
            )
          : null}
      </div>

      {!compact && !isBos && r.tax_summary.length > 0 ? (
        <table className="rcpt-tax" aria-label="GST summary">
          <thead>
            <tr>
              <th scope="col">GST</th>
              <th scope="col">Taxable</th>
              {showIgst ? (
                <th scope="col">IGST</th>
              ) : (
                <>
                  <th scope="col">CGST</th>
                  <th scope="col">SGST</th>
                </>
              )}
            </tr>
          </thead>
          <tbody>
            {r.tax_summary.map((row) => (
              <tr key={row.rate}>
                <td>{pct(row.rate)}%</td>
                <td>{formatAmount(row.taxable_value)}</td>
                {showIgst ? (
                  <td>{formatAmount(row.igst_amount)}</td>
                ) : (
                  <>
                    <td>
                      {formatAmount(row.cgst_amount)}
                      <div className="rcpt-sub">@{pct(row.cgst_rate)}%</div>
                    </td>
                    <td>
                      {formatAmount(row.sgst_amount)}
                      <div className="rcpt-sub">@{pct(row.sgst_rate)}%</div>
                    </td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row">Total</th>
              <td>{formatAmount(r.taxable_value)}</td>
              {showIgst ? (
                <td>{formatAmount(r.igst_total)}</td>
              ) : (
                <>
                  <td>{formatAmount(r.cgst_total)}</td>
                  <td>{formatAmount(r.sgst_total)}</td>
                </>
              )}
            </tr>
          </tfoot>
        </table>
      ) : null}

      <div className="rcpt-totals">
        {!compact && !isBos && Number(r.tax_amount) > 0 ? (
          <div>
            <span>{inclusive ? "GST included" : "Total GST"}</span>
            <span>{money(r.tax_amount)}</span>
          </div>
        ) : null}
        {roundOff !== 0 ? (
          <div>
            <span>Round off</span>
            <span>
              {roundOff > 0 ? "+" : "−"}
              {money(Math.abs(roundOff))}
            </span>
          </div>
        ) : null}
        <div className="rcpt-grand">
          <span>Grand total</span>
          <span>{money(r.grand_total)}</span>
        </div>
      </div>
      {r.amount_in_words && !compact ? <p className="rcpt-words">{r.amount_in_words}</p> : null}

      {r.payments.length > 0 ? (
        <div className="rcpt-pays">
          {r.payments.map((p, i) => (
            <div key={`${p.method}-${i}`}>
              <span>
                Paid · {p.method.toUpperCase()}
                {p.reference ? ` · ${p.reference}` : ""}
              </span>
              <span>{money(p.amount)}</span>
            </div>
          ))}
          {Number(r.amount_due) > 0 ? (
            <div className="rcpt-strong">
              <span>Balance due</span>
              <span>{money(r.amount_due)}</span>
            </div>
          ) : null}
        </div>
      ) : null}

      {r.upi_qr ? (
        <section className="rcpt-upi" aria-label="Pay by UPI">
          <QrCode
            value={r.upi_qr.uri}
            size={paper === "58" ? 132 : 168}
            label={`UPI QR to pay ${money(r.upi_qr.amount)} to ${r.upi_qr.vpa}`}
          />
          <div>Scan to pay {money(r.upi_qr.amount)}</div>
          <div className="rcpt-sub">UPI: {r.upi_qr.vpa}</div>
        </section>
      ) : null}

      {r.legend || showRc || (r.fssai_line && !fssaiInHead) || r.footer ? (
        <footer className="rcpt-foot">
          {r.legend ? <p className="rcpt-strong">{r.legend}</p> : null}
          {showRc ? <p>Tax payable on reverse charge: No</p> : null}
          {r.fssai_line && !fssaiInHead ? <p>{r.fssai_line}</p> : null}
          {r.footer ? <p className="rcpt-thanks">{r.footer}</p> : null}
        </footer>
      ) : null}
    </article>
  );
}
