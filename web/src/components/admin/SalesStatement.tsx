"use client";

import "@/styles/sales-statement.css";

import {
  statementPageCss,
  type SalesStatement as Statement,
  type StatementPaper,
  type StatementRow,
} from "@/lib/admin/salesStatement";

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
 * The printed sales statement (reporting.md § Print sales statement). 80 mm: one narrow
 * 72 mm column for bill paper. A4: a full-width page (§ Paper choice). Print CSS in
 * styles/sales-statement.css hides everything else on the page while this sheet is on screen;
 * the @page rule for the picked paper is rendered here.
 */
export function SalesStatementSheet({
  statement,
  paper = "80mm",
}: {
  statement: Statement;
  paper?: StatementPaper;
}) {
  return (
    <>
      <style>{statementPageCss(paper)}</style>
      {paper === "a4" ? <A4Sheet s={statement} /> : <ThermalSheet s={statement} />}
    </>
  );
}

function ItemsNotes({ s }: { s: Statement }) {
  return (
    <>
      {s.itemsTopOnly ? <div className="ss-small">Top 10 items only</div> : null}
      {s.items.length > 0 && s.itemsNote ? <div className="ss-small">{s.itemsNote}</div> : null}
    </>
  );
}

function A4Sheet({ s }: { s: Statement }) {
  return (
    <div className="ss-print-root ss-a4-root">
      <article className="ss-a4" aria-label="Sales statement">
        <header className="ss-a4-head">
          <div>
            {s.shopName ? <h3 className="ss-a4-shop">{s.shopName}</h3> : null}
            {s.branchName ? <div className="ss-a4-branch">{s.branchName}</div> : null}
          </div>
          <div className="ss-a4-meta">
            <div className="ss-a4-title">SALES STATEMENT</div>
            <div className="ss-a4-period">
              {s.period.oneDay ? s.period.from : `${s.period.from} – ${s.period.to}`}
            </div>
            <div className="ss-small">Printed {s.printedAt}</div>
          </div>
        </header>

        <div className="ss-a4-blocks">
          <section className="ss-a4-block">
            <h4>Sales</h4>
            <Rows rows={s.sales} />
          </section>
          <section className="ss-a4-block">
            <h4>Money received</h4>
            <Rows rows={s.money} />
          </section>
        </div>

        <section className="ss-a4-items-sec">
          <h4>Items sold</h4>
          {s.items.length === 0 ? (
            <div>No closed bills</div>
          ) : (
            <table className="ss-a4-items">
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
          <ItemsNotes s={s} />
        </section>
        <footer className="ss-a4-foot">Printed from MeelMate</footer>
      </article>
    </div>
  );
}

function ThermalSheet({ s }: { s: Statement }) {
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
          <ItemsNotes s={s} />
        </section>
        <div className="ss-center ss-small ss-end">— End of statement —</div>
      </article>
    </div>
  );
}
