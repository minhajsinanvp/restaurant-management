"use client";

import "@/styles/sales-statement.css";

import type { SalesStatement as Statement, StatementRow } from "@/lib/admin/salesStatement";

function Rows({ rows }: { rows: StatementRow[] }) {
  return (
    <>
      {rows.map((r) => (
        <div key={r.label} className={r.strong ? "ss-row ss-strong" : "ss-row"}>
          <span>{r.label}</span>
          <span>{r.value}</span>
        </div>
      ))}
    </>
  );
}

/**
 * The printed sales statement (reporting.md § Print sales statement): one narrow column that
 * prints the same on 80 mm thermal paper and on A4. Print CSS in styles/sales-statement.css
 * hides everything else on the page while this sheet is on screen.
 */
export function SalesStatementSheet({ statement }: { statement: Statement }) {
  const s = statement;
  return (
    <div className="ss-print-root">
      <article className="ss-sheet" aria-label="Sales statement">
        {s.shopName ? <h3>{s.shopName}</h3> : null}
        {s.branchName ? <div className="ss-center">{s.branchName}</div> : null}
        <div className="ss-center ss-title">SALES STATEMENT</div>
        {s.period.oneDay ? (
          <div className="ss-center">{s.period.from}</div>
        ) : (
          <>
            <div className="ss-row">
              <span>From</span>
              <span>{s.period.from}</span>
            </div>
            <div className="ss-row">
              <span>To</span>
              <span>{s.period.to}</span>
            </div>
          </>
        )}
        <div className="ss-row ss-small">
          <span>Printed</span>
          <span>{s.printedAt}</span>
        </div>

        <section className="ss-sec">
          <div className="ss-sec-title">Sales</div>
          <Rows rows={s.sales} />
        </section>

        <section className="ss-sec">
          <div className="ss-sec-title">Money received</div>
          <Rows rows={s.money} />
        </section>

        <section className="ss-sec">
          <div className="ss-sec-title">Items sold</div>
          {s.items.length === 0 ? (
            <div className="ss-center">No closed bills</div>
          ) : (
            <table className="ss-items">
              <thead>
                <tr>
                  <th scope="col">Item</th>
                  <th scope="col">Qty</th>
                  <th scope="col">Amount</th>
                </tr>
              </thead>
              <tbody>
                {s.items.map((it) => (
                  <tr key={it.name}>
                    <td>{it.name}</td>
                    <td>{it.qty}</td>
                    <td>{it.amount}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {s.itemsTopOnly ? <div className="ss-small">Top 10 items only</div> : null}
          {s.items.length > 0 && s.itemsNote ? <div className="ss-small">{s.itemsNote}</div> : null}
        </section>
        <div className="ss-center ss-small ss-end">— End of statement —</div>
      </article>
    </div>
  );
}
