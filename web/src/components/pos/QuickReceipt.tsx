"use client";

import { moneyUnits, multiplyMoney } from "@/lib/money";
import type { QuickCartLine, QuickTotals } from "@/lib/pos/quickBill";

/**
 * Quick bill panel drawn as the slip (quick-bill.md "Bill panel = receipt preview"): shop
 * name, token / order type / time, rows, subtotal + discount (when there is one), packing, GST, TOTAL. Paper width is the printer's
 * (set by support on the print app), so the preview just fills the panel. Editable rows carry − qty +;
 * a printed bill is dimmed under a PRINTED · NOT PAID stamp.
 */
export function QuickReceipt({
  shopName,
  subtitle,
  meta,
  lines,
  totals,
  totalText,
  taxLabel,
  showTax,
  discountLabel,
  money,
  printed = false,
  stamp = "Printed",
  fixedLines = [],
  busy = false,
  onQty,
  emptyText,
}: {
  shopName: string;
  subtitle?: string;
  /** Left · middle · right of the meta row, e.g. ["Token 12", "Eat here", "12:41 pm"]. */
  meta: [string, string, string];
  lines: readonly QuickCartLine[];
  totals: Pick<QuickTotals, "packing" | "tax" | "round_off"> & Partial<Pick<QuickTotals, "subtotal" | "discount">>;
  totalText: string;
  taxLabel: string;
  showTax: boolean;
  /** "Discount 10% · Regular customer": shown with Subtotal when `totals.discount` > 0. */
  discountLabel?: string;
  money: (v: string | number | null | undefined) => string;
  printed?: boolean;
  /** Stamp headline over a printed slip ("Printed"; "Bill" when the update was not printed). */
  stamp?: string;
  /** Add items mode: rows already on the bill, shown read-only above the new ones. */
  fixedLines?: readonly QuickCartLine[];
  busy?: boolean;
  /** Present → rows get − qty + (qty 0 removes the row). */
  onQty?: (key: string, qty: number) => void;
  emptyText?: string;
}) {
  return (
    <div className={`qr-paper${printed ? " is-printed" : ""}`}>
      <div className="qr-slip">
        <div className="qr-shop">{shopName}</div>
        {subtitle ? <div className="qr-sub">{subtitle}</div> : null}
        <div className="qr-meta">
          {meta.map((m, i) => (
            <span key={i}>{m}</span>
          ))}
        </div>
        <div className="qr-rule" />
        {/* Only the rows scroll (desktop); the totals below stay in view. */}
        <div className="qr-slip__rows">
          {fixedLines.length ? (
            <ul className="qr-lines qr-lines--fixed" aria-label="Already on the bill">
              {fixedLines.map((line) => (
                <li key={line.key} className="qr-line">
                  <div className="qr-line__main">
                    <span className="qr-line__name">{line.name}</span>
                    {line.modifier_names.length ? (
                      <span className="qr-line__sub">+ {line.modifier_names.join(" + ")}</span>
                    ) : null}
                  </div>
                  <span className="qr-line__qty">×{line.qty}</span>
                  <span className="qr-line__amt">{money(multiplyMoney(line.unit_price, line.qty))}</span>
                </li>
              ))}
            </ul>
          ) : null}
          {fixedLines.length ? <div className="qr-new-label">+ New items</div> : null}
          {lines.length === 0 ? (
            <p className="qr-empty">{emptyText}</p>
          ) : (
            <ul className={`qr-lines${fixedLines.length ? " qr-lines--new" : ""}`}>
              {lines.map((line) => (
                <li key={line.key} className="qr-line">
                  <div className="qr-line__main">
                    <span className="qr-line__name">{line.name}</span>
                    {line.modifier_names.length ? (
                      <span className="qr-line__sub">+ {line.modifier_names.join(" + ")}</span>
                    ) : null}
                    {line.kitchen_note ? <span className="qr-line__sub">“{line.kitchen_note}”</span> : null}
                    {line.qty > 1 ? <span className="qr-line__sub">@ {money(line.unit_price)}</span> : null}
                  </div>
                  {onQty ? (
                    <div className="qr-step" role="group" aria-label={`${line.name} quantity`}>
                      <button
                        type="button"
                        disabled={busy}
                        aria-label={line.qty === 1 ? `Remove ${line.name}` : `One less ${line.name}`}
                        onClick={() => onQty(line.key, line.qty - 1)}
                      >
                        −
                      </button>
                      <span aria-live="polite">{line.qty}</span>
                      <button
                        type="button"
                        disabled={busy}
                        aria-label={`One more ${line.name}`}
                        onClick={() => onQty(line.key, line.qty + 1)}
                      >
                        +
                      </button>
                    </div>
                  ) : (
                    <span className="qr-line__qty">×{line.qty}</span>
                  )}
                  <span className="qr-line__amt">{money(multiplyMoney(line.unit_price, line.qty))}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        {lines.length || fixedLines.length ? (
          <div className="qr-slip__totals">
            <div className="qr-rule" />
            <dl className="qr-totals">
              {moneyUnits(totals.discount) > 0 ? (
                <>
                  <div>
                    <dt>Subtotal</dt>
                    <dd>{money(totals.subtotal)}</dd>
                  </div>
                  <div className="qr-totals__discount">
                    <dt>{discountLabel || "Discount"}</dt>
                    <dd>−{money(totals.discount)}</dd>
                  </div>
                </>
              ) : null}
              {moneyUnits(totals.packing) > 0 ? (
                <div>
                  <dt>Packing</dt>
                  <dd>{money(totals.packing)}</dd>
                </div>
              ) : null}
              {showTax && moneyUnits(totals.tax) > 0 ? (
                <div>
                  <dt>{taxLabel}</dt>
                  <dd>{money(totals.tax)}</dd>
                </div>
              ) : null}
              {moneyUnits(totals.round_off) !== 0 ? (
                <div>
                  <dt>Round off</dt>
                  <dd>{money(totals.round_off)}</dd>
                </div>
              ) : null}
              <div className="qr-totals__grand">
                <dt>Total</dt>
                <dd>{totalText}</dd>
              </div>
            </dl>
          </div>
        ) : null}
      </div>
      {printed ? (
        <div className="qr-stamp" aria-hidden="true">
          {stamp}
          <small>Not paid</small>
        </div>
      ) : null}
    </div>
  );
}
