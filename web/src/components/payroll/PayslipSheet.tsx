"use client";

import "@/styles/sales-statement.css";

import { statementPageCss, type StatementPaper } from "@/lib/admin/salesStatement";
import { formatDateTime } from "@/lib/datetime";
import { payslipLines, type Payslip, type PayslipRow } from "@/lib/payroll";

function Rows({ rows }: { rows: PayslipRow[] }) {
  return (
    <>
      {rows.map((r, i) => (
        <div key={`${r.label}-${i}`} className={r.strong ? "ss-row ss-strong" : "ss-row"}>
          <span>{r.label}</span>
          <span>{r.value}</span>
        </div>
      ))}
    </>
  );
}

/**
 * The printed payslip (payroll.md § Web): browser print on 80 mm bill paper or A4, drawn with
 * the Reports › Print sheet styles (styles/sales-statement.css hides the rest of the page while
 * it is on screen; the @page rule for the picked paper is rendered here).
 */
export function PayslipSheet({ slip, paper = "80mm" }: { slip: Payslip; paper?: StatementPaper }) {
  const lines = payslipLines(slip);
  // printed_at may be ISO or already the shop's local text ("30 Nov 2026, 6:00 pm").
  const printed = /^\d{4}-\d{2}-\d{2}T/.test(slip.printed_at || "")
    ? formatDateTime(slip.printed_at)
    : slip.printed_at || formatDateTime(new Date().toISOString());
  if (paper === "a4") {
    return (
      <>
        <style>{statementPageCss(paper)}</style>
        <div className="ss-print-root ss-a4-root">
          <article className="ss-a4" aria-label="Payslip">
            <header className="ss-a4-head">
              <div>
                {slip.shop_name ? <h3 className="ss-a4-shop">{slip.shop_name}</h3> : null}
                {slip.address ? <div className="ss-a4-branch">{slip.address}</div> : null}
              </div>
              <div className="ss-a4-meta">
                <div className="ss-a4-title">PAYSLIP</div>
                <div className="ss-a4-period">{slip.month_label}</div>
                <div className="ss-small">Printed {printed}</div>
              </div>
            </header>
            <div className="ss-a4-blocks">
              <section className="ss-a4-block">
                <h4>Staff</h4>
                <Rows rows={lines.head} />
              </section>
              <section className="ss-a4-block">
                <h4>Earned</h4>
                <Rows rows={lines.earnings} />
              </section>
            </div>
            <div className="ss-a4-blocks">
              <section className="ss-a4-block">
                <h4>Payments</h4>
                {slip.payments.length === 0 ? <div className="ss-small">No payments yet</div> : null}
                <Rows rows={lines.payments} />
              </section>
              <section className="ss-a4-block">
                <h4>Balance</h4>
                <Rows rows={[lines.final]} />
                {slip.locked ? <div className="ss-small">Month locked</div> : null}
              </section>
            </div>
            <div className="ss-a4-blocks">
              <div>Signature (staff): ________________</div>
              <div>Signature (owner): ________________</div>
            </div>
            <footer className="ss-a4-foot">Printed from MeelMate</footer>
          </article>
        </div>
      </>
    );
  }
  return (
    <>
      <style>{statementPageCss(paper)}</style>
      <div className="ss-print-root">
        <article className="ss-sheet" aria-label="Payslip">
          {slip.shop_name ? <h3>{slip.shop_name}</h3> : null}
          {slip.address ? <div className="ss-center ss-small">{slip.address}</div> : null}
          <div className="ss-center ss-title">PAYSLIP</div>
          <div className="ss-row ss-small">
            <span>Printed</span>
            <span>{printed}</span>
          </div>
          <section className="ss-sec">
            <Rows rows={lines.head} />
          </section>
          <section className="ss-sec">
            <div className="ss-sec-title">Earned</div>
            <Rows rows={lines.earnings} />
          </section>
          <section className="ss-sec">
            <div className="ss-sec-title">Payments</div>
            {slip.payments.length === 0 ? <div className="ss-small">No payments yet</div> : null}
            <Rows rows={lines.payments} />
          </section>
          <section className="ss-sec">
            <Rows rows={[lines.final]} />
            {slip.locked ? <div className="ss-small">Month locked</div> : null}
          </section>
          <div className="ss-sec ss-end">Received: ________________</div>
        </article>
      </div>
    </>
  );
}
