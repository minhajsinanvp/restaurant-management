"use client";

import type { Voucher } from "@/lib/expenses";
import { formatCurrency } from "@/lib/money";

/**
 * The expense / salary voucher as it prints on 80 mm bill paper (expenses.md § Voucher slip):
 * shop name, address, title, rows label-left / value-right, AMOUNT big, "Given by" and
 * "Received" lines. `printable` makes it the only thing `window.print()` prints (styles/
 * expenses.css § print), on an 80 mm page.
 */
export function VoucherSlip({ voucher, printable = false }: { voucher: Voucher; printable?: boolean }) {
  const rows = voucher.rows;
  // The approved slip has a rule after Voucher / Date, before the expense lines.
  const splitAt = rows.findIndex((r) => r.label === "Date") + 1;
  const head = splitAt > 0 ? rows.slice(0, splitAt) : [];
  const body = splitAt > 0 ? rows.slice(splitAt) : rows;
  const [given, ...rest] = voucher.footer;
  return (
    <div className={printable ? "exp-print-root" : undefined}>
      {printable ? <style>{"@media print { @page { size: 80mm auto; margin: 3mm; } }"}</style> : null}
      <div className="exp-slip" aria-label={voucher.title.toLowerCase()}>
        {voucher.shop_name ? <div className="c b">{voucher.shop_name.toUpperCase()}</div> : null}
        {voucher.address ? <div className="c">{voucher.address}</div> : null}
        <hr />
        <div className="c b">{voucher.title}</div>
        {voucher.is_copy ? <div className="c b">COPY</div> : null}
        {voucher.cancelled ? (
          <div className="c b">
            CANCELLED{voucher.cancel_reason ? `: ${voucher.cancel_reason}` : ""}
          </div>
        ) : null}
        <hr />
        {head.map((r) => (
          <div className="r" key={`h-${r.label}`}>
            <span>{r.label}</span>
            <span>{r.value}</span>
          </div>
        ))}
        {head.length ? <hr /> : null}
        {body.map((r) => (
          <div key={`b-${r.label}`}>
            <div className="r">
              <span>{r.label}</span>
              <span>{r.value}</span>
            </div>
            {r.label === "Type" && voucher.type_ml ? (
              <div className="ml" lang="ml">
                {voucher.type_ml}
              </div>
            ) : null}
          </div>
        ))}
        <hr />
        <div className="r b big">
          <span>AMOUNT</span>
          <span>{formatCurrency(voucher.amount, voucher.currency_code)}</span>
        </div>
        <hr />
        {given ? <div>{given}</div> : null}
        {rest.map((line) => (
          <div key={line} className="gap">
            {line}
          </div>
        ))}
      </div>
    </div>
  );
}
