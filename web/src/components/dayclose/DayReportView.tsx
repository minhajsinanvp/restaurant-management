"use client";

import "@/styles/day-close.css";

import { formatBusinessDate, formatDateTime } from "@/lib/datetime";
import { money, type DayReport } from "@/lib/dayClose";
import { tillExpenseLabel, tillExpensesCash } from "@/lib/expenses";

function Row({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className={`dc-row${strong ? " dc-strong" : ""}`}>
      <span>{label}</span>
      <span>{value}</span>
    </div>
  );
}

const METHOD_LABEL: Record<string, string> = { cash: "Cash", upi: "UPI", card: "Card" };

/**
 * X (live) or Z (final) report as an 80mm receipt. Wrap in `.dc-print-root` to make it
 * the only thing `window.print()` prints. Shared by POS Day and Admin Day close.
 */
export function DayReportView({ report, duplicate = false }: { report: DayReport; duplicate?: boolean }) {
  const cur = report.currency_code || "INR";
  const m = (v: string | null | undefined) => money(v, cur);
  const close = report.close;
  const variance = close ? Number(close.variance) : 0;
  const hasItemKeys =
    report.sales.item_discount != null || report.sales.no_charge != null || report.sales.no_charge_lines != null;
  return (
    <div className="dc-receipt" aria-label={report.kind === "z" ? "Z report" : "X report"}>
      {/* 80 mm thermal page; inline so the size never leaks into other pages' print. */}
      <style>{"@media print { @page { size: 80mm auto; margin: 3mm; } }"}</style>
      <h3>{report.kind === "z" ? `Z REPORT #${report.number ?? ""}` : "X REPORT (interim)"}</h3>
      {duplicate ? <div className="dc-center dc-strong">DUPLICATE</div> : null}
      <div className="dc-center">{report.shop.name}</div>
      {report.branch.name && report.branch.name !== report.shop.name ? (
        <div className="dc-center">{report.branch.name}</div>
      ) : null}
      <div className="dc-sec">
        <Row label="Business date" value={formatBusinessDate(report.session.business_date)} />
        <Row label="Opened" value={formatDateTime(report.session.opened_at)} />
        <Row label="Opened by" value={report.session.opened_by || "—"} />
        <Row label={report.kind === "z" ? "Closed" : "As of"} value={formatDateTime(report.session.period_end)} />
        {close ? <Row label="Closed by" value={close.closed_by} /> : null}
      </div>

      <div className="dc-sec">
        <div className="dc-sec-title">Sales</div>
        <Row label="Bills closed" value={String(report.sales.bills)} />
        <Row label="Gross (before discount)" value={m(report.sales.subtotal)} />
        {/* Item adjustments (line-discounts.md) come before the bill discount; older reports lack them. */}
        {hasItemKeys ? (
          <>
            <Row label="Item discounts" value={`-${m(report.sales.item_discount ?? "0")}`} />
            <Row
              label={`Complimentary (${report.sales.no_charge_lines ?? 0} item${report.sales.no_charge_lines === 1 ? "" : "s"})`}
              value={`-${m(report.sales.no_charge ?? "0")}`}
            />
            <Row label="Bill discounts" value={`-${m(report.sales.discount_total)}`} />
            <Row label="Bills with a discount" value={String(report.sales.discounted_bills)} />
          </>
        ) : (
          <Row label={`Discounts (${report.sales.discounted_bills})`} value={`-${m(report.sales.discount_total)}`} />
        )}
        <Row label="Service charge" value={m(report.sales.service_charge_total)} />
        {/* Parcel packing (packing-charge.md); reports made before the key keep their layout. */}
        {report.sales.packing != null ? <Row label="Packing charges" value={m(report.sales.packing)} /> : null}
        <Row label="Tax" value={m(report.sales.tax_total)} />
        <Row label="Round off" value={m(report.sales.round_off_total)} />
        <Row label="Net sales" value={m(report.sales.net_sales)} strong />
      </div>

      {report.sales.tax_by_rate.length ? (
        <div className="dc-sec">
          <div className="dc-sec-title">Tax by rate</div>
          {report.sales.tax_by_rate.map((t) => (
            <div key={t.rate}>
              <Row label={`${Number(t.rate)}% on ${m(t.taxable)}`} value={m(t.tax)} />
              {/* A rate can carry both intra-state (CGST/SGST) and inter-state (IGST) bills. */}
              {Number(t.cgst) > 0 || Number(t.sgst) > 0 || Number(t.igst) === 0 ? (
                <Row label="  CGST / SGST" value={`${m(t.cgst)} / ${m(t.sgst)}`} />
              ) : null}
              {Number(t.igst) > 0 ? <Row label="  IGST" value={m(t.igst)} /> : null}
            </div>
          ))}
        </div>
      ) : null}

      <div className="dc-sec">
        <div className="dc-sec-title">Payments</div>
        {Object.entries(report.payments).map(([k, v]) => (
          <Row key={k} label={`${METHOD_LABEL[k] || k} (${v.count})`} value={m(v.amount)} />
        ))}
        <Row label="Total received" value={m(report.payments_total)} strong />
        {Object.entries(report.payments).some(([, v]) => Number(v.tips || 0) > 0) ? (
          <Row
            label="Tips"
            value={m(String(Object.values(report.payments).reduce((s, v) => s + Number(v.tips || 0), 0)))}
          />
        ) : null}
      </div>

      <div className="dc-sec">
        <div className="dc-sec-title">Refunds &amp; voids</div>
        <Row label="Refunds (credit notes)" value={m(report.refunds_total)} />
        <Row label={`Voided lines (${report.voids.lines})`} value={m(report.voids.value)} />
        <Row label="Cancelled orders" value={String(report.voids.cancelled_orders)} />
      </div>

      <div className="dc-sec">
        <div className="dc-sec-title">Cash drawer</div>
        <Row label="Opening float" value={m(report.cash.opening_float)} />
        <Row label="+ Cash sales" value={m(report.cash.cash_sales)} />
        {Number(report.cash.cash_tips) > 0 ? <Row label="+ Cash tips" value={m(report.cash.cash_tips)} /> : null}
        <Row label="+ Pay-ins" value={m(report.cash.pay_ins)} />
        <Row label="- Pay-outs" value={m(report.cash.pay_outs)} />
        {/* expenses.md § Day close effect: cash expenses are their own line (older reports have none). */}
        {tillExpensesCash(report.cash) != null ? (
          <Row label="- Expenses (cash)" value={m(tillExpensesCash(report.cash))} />
        ) : null}
        <Row label="- Cash refunds" value={m(report.cash.cash_refunds)} />
        <Row
          label="Expected in drawer"
          value={report.cash.expected_cash == null ? "shown after count" : m(report.cash.expected_cash)}
          strong
        />
        {close ? (
          <>
            <Row label="Counted" value={m(close.counted_cash)} strong />
            <div className={`dc-row dc-strong${variance !== 0 ? " dc-warn" : ""}`}>
              <span>Variance</span>
              <span>
                {variance > 0 ? "+" : ""}
                {m(close.variance)}
              </span>
            </div>
            {close.variance_approved_by ? <Row label="Variance OK by" value={close.variance_approved_by} /> : null}
            {Object.keys(close.denominations || {}).length ? (
              <div style={{ marginTop: "0.3rem" }}>
                {Object.entries(close.denominations)
                  .sort((a, b) => Number(b[0]) - Number(a[0]))
                  .map(([face, n]) => (
                    <Row key={face} label={`${face} × ${n}`} value={m(String(Number(face) * n))} />
                  ))}
              </div>
            ) : null}
          </>
        ) : null}
      </div>

      {report.cash_movements.length ? (
        <div className="dc-sec">
          <div className="dc-sec-title">Petty cash</div>
          {report.cash_movements.map((mv, i) => (
            <Row
              key={i}
              label={`${mv.kind === "pay_in" ? "IN" : "OUT"} ${mv.reason}${mv.by ? ` (${mv.by})` : ""}`}
              value={`${mv.kind === "pay_in" ? "" : "-"}${m(mv.amount)}`}
            />
          ))}
        </div>
      ) : null}

      {report.expense_rows?.length ? (
        <div className="dc-sec">
          <div className="dc-sec-title">Expenses</div>
          {report.expense_rows.map((row, i) => (
            <Row key={`${row.number}-${i}`} label={tillExpenseLabel(row)} value={`-${m(row.amount)}`} />
          ))}
          {report.expenses ? (
            <>
              <Row label={`Cash (${report.expenses.cash.count})`} value={m(report.expenses.cash.amount)} />
              {report.expenses.upi.count ? (
                <Row label={`UPI, not in drawer (${report.expenses.upi.count})`} value={m(report.expenses.upi.amount)} />
              ) : null}
              <Row label="Expenses total" value={m(report.expenses.total)} strong />
            </>
          ) : null}
        </div>
      ) : null}

      <div className="dc-sec">
        <Row label="Open bills" value={String(report.open_bills_count)} />
        <Row label="Open orders" value={String(report.open_orders_count)} />
        {close?.force_closed ? (
          <div className="dc-warn">
            Force-closed by {close.force_approved_by || "manager"}: {close.force_close_reason}
          </div>
        ) : null}
        {close?.notes ? <div>Notes: {close.notes}</div> : null}
      </div>
      <div className="dc-sec dc-center">Printed {formatDateTime(new Date().toISOString())}</div>
    </div>
  );
}
