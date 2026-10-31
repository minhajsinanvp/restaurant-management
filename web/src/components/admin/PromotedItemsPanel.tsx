"use client";

import { qtyLabel } from "@/lib/admin/dayReport";
import {
  hasPromotions,
  promotedEndNote,
  promotedTimes,
  staffQtyParts,
  type PromotedReport,
} from "@/lib/admin/promotedReport";

type Props = {
  /** null while loading, after an error, or on an older API (then the box is hidden). */
  report: PromotedReport | null;
  /** API error text (already carries the request ref); 403 / 404 never get here. */
  error: string | null;
};

/**
 * Admin → Reports → Sales → Promoted items (promote-item.md § Reports → Sales), after Top items
 * and before Staff: each promotion in the period with its plates and who took them. Hidden when
 * the period had no promotion.
 */
export function PromotedItemsPanel({ report, error }: Props) {
  if (!error && !hasPromotions(report)) return null;
  const best = report ? staffQtyParts(report.by_staff) : [];

  return (
    <section className="panel promo-rpt" style={{ marginTop: "1rem" }} aria-labelledby="promoted-items-title">
      <div className="rpt-head">
        <h2 id="promoted-items-title">Promoted items</h2>
        <p className="muted">Plates ordered while promoted, by the person who took the order.</p>
      </div>
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}
      {hasPromotions(report) ? (
        <>
          <div className="admin-table-scroll" role="region" aria-label="Promoted items" tabIndex={0}>
            <table className="table promo-rpt__table">
              <thead>
                <tr>
                  <th scope="col">Item</th>
                  <th scope="col">Promoted</th>
                  <th scope="col" className="is-num">
                    Sold
                  </th>
                  <th scope="col">By staff</th>
                </tr>
              </thead>
              <tbody>
                {report.items.map((item) => {
                  const t = promotedTimes(item, report);
                  const note = promotedEndNote(item);
                  const people = staffQtyParts(item.by_staff);
                  return (
                    <tr key={item.promotion_id}>
                      <td>
                        <strong>{item.name}</strong>
                      </td>
                      <td>
                        {t.start} → {t.end ?? "now"}
                        {t.on ? <span className="promo-rpt__on">ON</span> : null}
                        {note ? <span className="promo-rpt__note">{note}</span> : null}
                      </td>
                      <td className="is-num">{qtyLabel(item.quantity)}</td>
                      <td className="promo-rpt__who">
                        {people.length === 0 ? (
                          <span className="muted">—</span>
                        ) : (
                          people.map((p, i) => (
                            <span key={p.key}>
                              {i > 0 ? " · " : ""}
                              <strong>{p.name}</strong> {p.qty}
                            </span>
                          ))
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {best.length > 0 ? (
            <p className="promo-rpt__best">
              Most promoted plates:{" "}
              {best.map((p, i) =>
                i === 0 ? (
                  <strong key={p.key}>
                    {p.name}, {p.qty}
                  </strong>
                ) : (
                  <span key={p.key}>
                    {" · "}
                    {p.name} {p.qty}
                  </span>
                ),
              )}
            </p>
          ) : null}
        </>
      ) : null}
    </section>
  );
}
