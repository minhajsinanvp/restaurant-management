"use client";

import { Fragment } from "react";

import { QrCode } from "@/components/QrCode";
import { isPricedModifier, lineModifiers } from "@/lib/lineModifiers";
import { formatCurrency } from "@/lib/money";
import { receiptDiscountLabel } from "@/lib/pos/lineDiscounts";
import { hasPacking, invoicePacking } from "@/lib/pos/packing";
import { shownToken } from "@/lib/pos/tokens";
import {
  BILL_AMOUNT_LABEL,
  billLook,
  formatAmount,
  isWholeAmount,
  itemRowsWhole,
  KHAMANG_THANKS,
  receiptWaiter,
  type Receipt,
  type ReceiptLine,
} from "@/lib/receipt";

import "@/styles/receipt.css";

export type Paper = "58" | "80";

type Fmt = (v: string | number | null | undefined) => string;
type AmountRow = { key: string; label: string; value: string };

/** "5.00" → "5", "2.50" → "2.5" */
function pct(v: string | null | undefined): string {
  const n = Number(v ?? 0);
  return Number.isFinite(n) ? String(Math.round(n * 100) / 100) : "0";
}

function qty(v: string): string {
  const n = Number(v);
  return Number.isFinite(n) ? String(n) : v;
}

/** What prints, decided from server values only (receipt.md § Compact bill; full layout without it). */
function billFacts(r: Receipt, compact: boolean) {
  const isBos = r.document_type === "bill_of_supply";
  const discount = Number(r.discount_amount || 0);
  const itemDiscount = Number(r.line_discount_amount || 0);
  const noCharge = Number(r.no_charge_amount || 0);
  const packing = invoicePacking(r);
  const mixedRates = new Set(r.lines.map((ln) => ln.tax_rate ?? "")).size > 1;
  const showSac = !compact || Boolean(r.buyer?.gstin); // B2C compact bills need no SAC
  return {
    compact,
    isBos,
    // tax-profile.md: prices already include GST — the server also sends the legend line.
    inclusive: r.prices_include_tax === true && !isBos,
    showIgst: r.inter_state || Number(r.igst_total) > 0,
    discount,
    itemDiscount,
    noCharge,
    packing,
    adjusted: itemDiscount > 0 || noCharge > 0 || discount > 0 || r.service_charge.applied || hasPacking(packing),
    taxed: !isBos && r.tax_summary.length > 0,
    manyRates: r.tax_summary.length > 1,
    fssaiInHead: compact && Boolean(r.supplier.fssai_license),
    /** "SAC 996331 · GST 18%" under an item ("" when nothing applies on a compact bill). */
    lineSub: (ln: ReceiptLine): string =>
      compact
        ? [
            showSac && ln.hsn_sac_code ? `SAC ${ln.hsn_sac_code}` : "",
            mixedRates && ln.tax_rate != null ? `GST ${pct(ln.tax_rate)}%` : "",
          ]
            .filter(Boolean)
            .join(" · ")
        : `${ln.hsn_sac_code ? `SAC ${ln.hsn_sac_code}` : ""}${ln.tax_rate != null ? ` · GST ${pct(ln.tax_rate)}%` : ""}`,
  };
}

type Facts = ReturnType<typeof billFacts>;

/**
 * Money rows between the items and the GST table / grand total, in print order: sub total,
 * adjustments, packing, taxable value and (compact) the CGST / SGST / IGST rows. Both looks
 * print exactly these rows; only the number format and alignment differ.
 */
function amountRows(r: Receipt, f: Facts, fmt: Fmt): AmountRow[] {
  const rows: AmountRow[] = [];
  const on = (taxable: string) => (f.manyRates ? ` on ${formatAmount(taxable)}` : "");
  if (!f.compact || f.adjusted) {
    rows.push({ key: "subtotal", label: f.inclusive ? "Sub total (incl. GST)" : "Sub total", value: fmt(r.subtotal) });
  }
  if (f.itemDiscount > 0) {
    rows.push({ key: "item-discounts", label: "Item discounts", value: `−${fmt(r.line_discount_amount)}` });
  }
  if (f.noCharge > 0) {
    rows.push({ key: "complimentary", label: "Complimentary", value: `−${fmt(r.no_charge_amount)}` });
  }
  if (f.discount > 0) {
    rows.push({
      key: "discount",
      label: `Discount${r.discount_reason ? ` (${r.discount_reason})` : ""}`,
      value: `−${fmt(r.discount_amount)}`,
    });
  }
  if (r.service_charge.applied) {
    rows.push({
      key: "service-charge",
      label: `${r.service_charge.label}${r.service_charge.type === "percent" ? ` @ ${pct(r.service_charge.value)}%` : ""}`,
      value: fmt(r.service_charge.amount),
    });
  }
  // Parcel bills (packing-charge.md): after service charge, before taxable value.
  if (hasPacking(f.packing)) rows.push({ key: "packing", label: "Packing charge", value: fmt(f.packing) });
  if (!f.isBos && (!f.compact || f.taxed)) {
    rows.push({ key: "taxable", label: "Taxable value", value: fmt(r.taxable_value) });
  }
  // Compact: "CGST 2.5%  18.69" rows instead of the GST table, no Total GST row.
  if (f.compact && f.taxed) {
    for (const row of r.tax_summary) {
      if (f.showIgst) {
        rows.push({
          key: `igst-${row.rate}`,
          label: `IGST ${pct(row.igst_rate || row.rate)}%${on(row.taxable_value)}`,
          value: fmt(row.igst_amount),
        });
      } else {
        rows.push(
          { key: `cgst-${row.rate}`, label: `CGST ${pct(row.cgst_rate)}%${on(row.taxable_value)}`, value: fmt(row.cgst_amount) },
          { key: `sgst-${row.rate}`, label: `SGST ${pct(row.sgst_rate)}%${on(row.taxable_value)}`, value: fmt(row.sgst_amount) },
        );
      }
    }
  }
  return rows;
}

/** Signed "Round off  +0.50" row, or null when the server rounded nothing. */
function roundOffRow(r: Receipt, fmt: Fmt): AmountRow | null {
  const n = Number(r.round_off || 0);
  if (!Number.isFinite(n) || n === 0) return null;
  return { key: "round-off", label: "Round off", value: `${n > 0 ? "+" : "−"}${fmt(Math.abs(n))}` };
}

function Rows({ rows }: { rows: AmountRow[] }) {
  return (
    <>
      {rows.map((row) => (
        <div key={row.key}>
          <span>{row.label}</span>
          <span>{row.value}</span>
        </div>
      ))}
    </>
  );
}

function Banners({ r }: { r: Receipt }) {
  return (
    <>
      {r.is_duplicate ? <div className="rcpt-duplicate">DUPLICATE</div> : null}
      {r.status === "void" ? <div className="rcpt-duplicate">VOID</div> : null}
    </>
  );
}

/** Header lines under the shop name (compact: FSSAI here, no State line). */
function SupplierLines({ r, f }: { r: Receipt; f: Facts }) {
  const s = r.supplier;
  return (
    <>
      {s.legal_name && s.legal_name !== s.trade_name ? <p>{s.legal_name}</p> : null}
      {s.branch_name ? <p>{s.branch_name}</p> : null}
      {s.address_lines.map((ln) => (
        <p key={ln}>{ln}</p>
      ))}
      {s.state_name && !f.compact ? (
        <p>
          State: {s.state_name} ({s.state_code})
        </p>
      ) : null}
      {s.phone ? <p>Ph: {s.phone}</p> : null}
      {s.gstin ? <p className="rcpt-strong">GSTIN: {s.gstin}</p> : null}
      {f.fssaiInHead ? <p>FSSAI: {s.fssai_license}</p> : null}
    </>
  );
}

function BuyerBlock({ buyer }: { buyer: Receipt["buyer"] }) {
  if (!buyer) return null;
  return (
    <section className="rcpt-buyer" aria-label="Billed to">
      <div className="rcpt-strong">Billed to</div>
      {buyer.name ? <div>{buyer.name}</div> : null}
      {buyer.address ? <div>{buyer.address}</div> : null}
      {buyer.phone ? <div>Ph: {buyer.phone}</div> : null}
      {buyer.gstin ? <div>GSTIN: {buyer.gstin}</div> : null}
    </section>
  );
}

/** Indented "+ Name" rows; price only when > 0 (already inside Rate). */
function ModifierRows({ line, price }: { line: ReceiptLine; price: Fmt }) {
  return (
    <>
      {lineModifiers(line.modifiers).map((m, mi) => (
        <div key={`${m.name}-${mi}`} className="rcpt-mod">
          + {m.name}
          {isPricedModifier(m.price) ? <span className="rcpt-mod-price"> {price(m.price)}</span> : null}
        </div>
      ))}
    </>
  );
}

function UpiBlock({ r, paper, fmt, money }: { r: Receipt; paper: Paper; fmt: Fmt; money: Fmt }) {
  if (!r.upi_qr) return null;
  return (
    <section className="rcpt-upi" aria-label="Pay by UPI">
      <QrCode
        value={r.upi_qr.uri}
        size={paper === "58" ? 132 : 168}
        label={`UPI QR to pay ${money(r.upi_qr.amount)} to ${r.upi_qr.vpa}`}
      />
      <div>Scan to pay {fmt(r.upi_qr.amount)}</div>
      <div className="rcpt-sub">UPI: {r.upi_qr.vpa}</div>
    </section>
  );
}

/** receipt.md § Bill looks: "Billing software: MeelMate", the bill's last line (both looks). */
function BrandLine({ text }: { text: string | undefined }) {
  const line = (text ?? "").trim();
  return line ? <p className="rcpt-brand">{line}</p> : null;
}

const billLabel = (r: Receipt) => (r.is_provisional ? r.document_title : `${r.document_title} ${r.invoice_number}`);

/**
 * Printable GST bill (Tax Invoice / Bill of Supply) rendered ONLY from the server
 * receipt payload (docs/v2/types/receipt.md) — no client-side tax maths. The shop's
 * `bill_look` (§ Bill looks) picks Classic (default) or the Khamang style.
 */
export function ReceiptView({ receipt, paper }: { receipt: Receipt; paper: Paper }) {
  return billLook(receipt) === "khamang" ? (
    <KhamangBill receipt={receipt} paper={paper} />
  ) : (
    <ClassicBill receipt={receipt} paper={paper} />
  );
}

/** Classic: § Compact bill (or the full layout for an older payload), big BILL AMOUNT. */
function ClassicBill({ receipt: r, paper }: { receipt: Receipt; paper: Paper }) {
  const cur = r.currency_code || "INR";
  const money: Fmt = (v) => formatCurrency(v, cur);
  // receipt.md § Compact bill (every bill): only the lines the law needs.
  const compact = r.layout === "compact";
  const f = billFacts(r, compact);
  // 58 mm: Item | Qty | Amount (no Rate column); 80 mm adds Rate.
  const narrow = paper === "58";
  const token = shownToken(r);
  const waiter = receiptWaiter(r);
  const showRc = !f.isBos && !compact;
  const roundOff = roundOffRow(r, money);

  return (
    <article className={`rcpt rcpt-${paper} rcpt-classic`} aria-label={billLabel(r)}>
      <Banners r={r} />

      <header className="rcpt-head">
        <h1>{r.supplier.trade_name}</h1>
        <SupplierLines r={r} f={f} />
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
            {/* § Bill looks: "Bill No" on every paid bill (never "Invoice No"). */}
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
        {/* § Bill looks: "Waiter: Anu" on its own line after the table / date rows (shop switch). */}
        {waiter ? (
          <div className="rcpt-waiter">
            <dt>Waiter:</dt> <dd>{waiter}</dd>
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

      <BuyerBlock buyer={r.buyer} />

      <table className="rcpt-lines">
        <thead>
          <tr>
            <th scope="col">Item</th>
            <th scope="col">Qty</th>
            {narrow ? null : <th scope="col">Rate</th>}
            <th scope="col">Amount</th>
          </tr>
        </thead>
        <tbody>
          {r.lines.map((ln, i) => {
            const sub = f.lineSub(ln);
            return (
              <Fragment key={`${ln.name}-${i}`}>
                <tr>
                  <td>
                    {ln.name}
                    <ModifierRows line={ln} price={money} />
                    {!compact || sub ? <div className="rcpt-sub">{sub}</div> : null}
                  </td>
                  <td>{qty(ln.quantity)}</td>
                  {narrow ? null : <td>{formatAmount(ln.unit_price)}</td>}
                  <td>{formatAmount(ln.amount)}</td>
                </tr>
                {/* Item adjustment under the line, e.g. "Complimentary (Staff meal)  −250.00". */}
                {ln.discount ? (
                  <tr className="rcpt-adj">
                    <td colSpan={narrow ? 2 : 3}>{receiptDiscountLabel(ln.discount)}</td>
                    <td>−{formatAmount(ln.discount.amount)}</td>
                  </tr>
                ) : null}
              </Fragment>
            );
          })}
        </tbody>
      </table>

      <div className="rcpt-totals">
        <Rows rows={amountRows(r, f, money)} />
      </div>

      {!compact && !f.isBos && r.tax_summary.length > 0 ? (
        <table className="rcpt-tax" aria-label="GST summary">
          <thead>
            <tr>
              <th scope="col">GST</th>
              <th scope="col">Taxable</th>
              {f.showIgst ? (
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
                {f.showIgst ? (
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
              {f.showIgst ? (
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
        {!compact && !f.isBos && Number(r.tax_amount) > 0 ? (
          <div>
            <span>{f.inclusive ? "GST included" : "Total GST"}</span>
            <span>{money(r.tax_amount)}</span>
          </div>
        ) : null}
        {roundOff ? <Rows rows={[roundOff]} /> : null}
        {/* § Bill looks: double-size BILL AMOUNT (was GRAND TOTAL); 58 mm puts the amount under the label. */}
        <div className="rcpt-grand">
          <span>{BILL_AMOUNT_LABEL}</span>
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

      <UpiBlock r={r} paper={paper} fmt={money} money={money} />

      {r.legend || showRc || (r.fssai_line && !f.fssaiInHead) || r.footer ? (
        <footer className="rcpt-foot">
          {r.legend ? <p className="rcpt-strong">{r.legend}</p> : null}
          {showRc ? <p>Tax payable on reverse charge: No</p> : null}
          {r.fssai_line && !f.fssaiInHead ? <p>{r.fssai_line}</p> : null}
          {r.footer ? <p className="rcpt-thanks">{r.footer}</p> : null}
        </footer>
      ) : null}

      <BrandLine text={r.brand_line} />
    </article>
  );
}

/**
 * Khamang style (receipt.md § Bill looks): the same values as Classic's compact bill, laid
 * out like the Kolhapur bill — capital shop name, big BILL, a bold details block, Item / Qty /
 * Rate / Amount table, right-aligned totals and a big BILL AMOUNT. Plain numbers, no currency sign.
 */
function KhamangBill({ receipt: r, paper }: { receipt: Receipt; paper: Paper }) {
  const money: Fmt = (v) => formatCurrency(v, r.currency_code || "INR");
  const plain: Fmt = (v) => formatAmount(v);
  const f = billFacts(r, true); // always the § Compact bill set of lines
  const narrow = paper === "58";
  const token = shownToken(r);
  // "180" on every item row only when every item row is whole; else all keep paise.
  const whole = itemRowsWhole(r.lines);
  const item: Fmt = (v) => formatAmount(v, whole && isWholeAmount(v) ? 0 : 2);
  // Paid → the bill number; open → the order number (never an OPEN-… reference).
  const number = r.is_provisional ? r.order_number : r.invoice_number;
  const table = r.at_table ? r.table_label : "";
  const waiter = receiptWaiter(r);
  const roundOff = roundOffRow(r, plain);
  const totals = roundOff ? [...amountRows(r, f, plain), roundOff] : amountRows(r, f, plain);
  const footer = (r.footer ?? "").trim() || KHAMANG_THANKS;

  return (
    <article className={`rcpt rcpt-${paper} rcpt-khamang`} aria-label={billLabel(r)}>
      {/* Banners stay above the shop name. */}
      <Banners r={r} />
      {r.is_no_charge ? <div className="rcpt-nc">COMPLIMENTARY — NO CHARGE</div> : null}

      <header className="rcpt-head rcpt-k-head">
        <h1>{(r.supplier.trade_name ?? "").toUpperCase()}</h1>
        <SupplierLines r={r} f={f} />
      </header>

      <div className="rcpt-k-heading">
        <div className="rcpt-k-title">{r.document_title}</div>
        {/* Takeaway token (takeaway-tokens.md), double size under BILL. */}
        {token !== null ? <div className="rcpt-k-token">TOKEN {token}</div> : null}
      </div>

      <dl className="rcpt-k-meta">
        {number ? (
          <div className="rcpt-k-no">
            <dt>{r.is_provisional ? "ORDER NO" : "BILL NO"}</dt>
            <dd>{number}</dd>
          </div>
        ) : null}
        {table ? (
          <div className="rcpt-k-table">
            <dt>TABLE</dt>
            <dd>{table}</dd>
          </div>
        ) : null}
        {/* § Bill looks: WAITER under BILL NO / TABLE when the shop prints it. */}
        {waiter ? (
          <div className="rcpt-k-wide rcpt-k-waiter">
            <dt>WAITER</dt>
            <dd>{waiter}</dd>
          </div>
        ) : null}
        <div className="rcpt-k-wide">
          <dt>DATE</dt>
          <dd>{r.issued_at_local}</dd>
        </div>
        {r.place_of_supply ? (
          <div className="rcpt-k-wide">
            <dt>PLACE OF SUPPLY</dt>
            <dd>
              {r.place_of_supply.state_name} ({r.place_of_supply.state_code})
            </dd>
          </div>
        ) : null}
      </dl>

      <BuyerBlock buyer={r.buyer} />

      <table className="rcpt-lines rcpt-k-lines">
        <thead>
          <tr>
            <th scope="col">Item</th>
            <th scope="col">Qty</th>
            {narrow ? null : <th scope="col">Rate</th>}
            <th scope="col">Amount</th>
          </tr>
        </thead>
        <tbody>
          {r.lines.map((ln, i) => {
            const sub = f.lineSub(ln);
            return (
              <Fragment key={`${ln.name}-${i}`}>
                <tr>
                  <td>
                    {ln.name.toUpperCase()}
                    <ModifierRows line={ln} price={item} />
                    {sub ? <div className="rcpt-sub">{sub}</div> : null}
                  </td>
                  {/* 58 mm: Item | Qty | Amount, the quantity on the item's own row (no Rate). */}
                  <td>{qty(ln.quantity)}</td>
                  {narrow ? null : <td>{item(ln.unit_price)}</td>}
                  <td>{item(ln.amount)}</td>
                </tr>
                {ln.discount ? (
                  <tr className="rcpt-adj">
                    <td colSpan={narrow ? 2 : 3}>{receiptDiscountLabel(ln.discount)}</td>
                    <td>−{plain(ln.discount.amount)}</td>
                  </tr>
                ) : null}
              </Fragment>
            );
          })}
        </tbody>
      </table>

      {totals.length > 0 ? (
        <div className="rcpt-totals rcpt-k-totals">
          <Rows rows={totals} />
        </div>
      ) : null}

      <div className="rcpt-grand rcpt-k-amount">
        <span>{BILL_AMOUNT_LABEL}</span>
        <span>{plain(r.grand_total)}</span>
      </div>

      {r.payments.length > 0 ? (
        <div className="rcpt-pays rcpt-k-pays">
          {r.payments.map((p, i) => (
            <div key={`${p.method}-${i}`}>
              <span>
                Paid by {p.method.toUpperCase()}
                {p.reference ? ` · ${p.reference}` : ""}
              </span>
              <span>{plain(p.amount)}</span>
            </div>
          ))}
          {Number(r.amount_due) > 0 ? (
            <div className="rcpt-strong">
              <span>Balance due</span>
              <span>{plain(r.amount_due)}</span>
            </div>
          ) : null}
        </div>
      ) : null}

      <UpiBlock r={r} paper={paper} fmt={plain} money={money} />

      {r.legend ? <p className="rcpt-strong rcpt-k-note">{r.legend}</p> : null}
      {r.fssai_line && !f.fssaiInHead ? <p className="rcpt-k-note">{r.fssai_line}</p> : null}

      <footer className="rcpt-foot rcpt-k-foot">
        <p className="rcpt-thanks">{footer}</p>
      </footer>

      <BrandLine text={r.brand_line} />
    </article>
  );
}
