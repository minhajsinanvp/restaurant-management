"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { api, ApiError } from "@/lib/admin/api";
import { formatMoney } from "@/lib/admin/dayReport";
import {
  profitRowName,
  sortProfitRows,
  type ItemProfitReport,
  type ProfitSort,
} from "@/lib/admin/itemProfit";

const SORTS: { value: ProfitSort; label: string }[] = [
  { value: "profit", label: "Profit" },
  { value: "margin", label: "Margin" },
  { value: "quantity", label: "Qty sold" },
  { value: "revenue", label: "Sales" },
];

/**
 * Profit per item and size for the report's dates (reporting.md § Item profit): sales before GST,
 * food cost from today's Production recipe (own size recipe or base × size share) × the stock's
 * cost per usable unit + the dish's other cost, profit and margin. Items without a
 * recipe or with an ingredient missing its cost are flagged, with the fix one tap away.
 */
export function ItemProfitPanel({ from, to, branch }: { from: string; to: string; branch: string }) {
  const [report, setReport] = useState<ItemProfitReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [sort, setSort] = useState<ProfitSort>("profit");

  useEffect(() => {
    if (!from || !to) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    const params = new URLSearchParams({ from, to, branch: branch || "all" });
    api<ItemProfitReport>(`/reporting/item-profit/?${params.toString()}`)
      .then((r) => {
        if (!cancelled) setReport(r);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setReport(null);
        setError(
          err instanceof ApiError && err.status === 404
            ? "Profit per item needs a newer server — it arrives with the next update."
            : err instanceof ApiError
              ? err.message
              : "Could not load profit per item",
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [from, to, branch]);

  if (error) return <div className="error">{error}</div>;
  if (!report) return <p className="muted">{loading ? "Loading profit per item…" : ""}</p>;

  const cur = report.currency_code;
  const rows = sortProfitRows(report.items, sort);
  const uncosted = report.items.filter((r) => r.cost_status !== "ok");
  const t = report.totals;

  return (
    <>
      <section className="panel report-compare" aria-labelledby="profit-totals-title" style={{ marginTop: "1rem" }}>
        <h2 id="profit-totals-title">Profit</h2>
        <p className="muted" style={{ marginTop: 0 }}>
          Sales before GST minus food cost (today&apos;s recipes and stock costs). Items without a recipe or a cost
          aren&apos;t in the profit figures.
        </p>
        <div className="report-compare__tiles">
          <div className="report-tile">
            <div className="stat-label">Food cost</div>
            <div className="stat-value">{formatMoney(cur, t.cost)}</div>
          </div>
          <div className="report-tile">
            <div className="stat-label">Profit</div>
            <div className="stat-value">{formatMoney(cur, t.profit)}</div>
          </div>
          <div className="report-tile">
            <div className="stat-label">Margin</div>
            <div className="stat-value">{t.margin_pct === null ? "—" : `${Number(t.margin_pct)}%`}</div>
          </div>
          <div className="report-tile">
            <div className="stat-label">Sales not costed</div>
            <div className="stat-value">
              {formatMoney(cur, String(Number(t.revenue) - Number(t.costed_revenue)))}
            </div>
          </div>
        </div>
        {uncosted.length > 0 ? (
          <p className="report-flag" role="status">
            {uncosted.length} item{uncosted.length === 1 ? "" : "s"} can&apos;t be costed yet.{" "}
            <Link href="/admin/production">Add recipes in Production</Link>; set stock costs in{" "}
            <Link href="/admin/inventory">Stock</Link>.
          </p>
        ) : null}
      </section>

      <section className="panel" aria-labelledby="profit-table-title" style={{ marginTop: "1rem" }}>
        <div className="hourly__head">
          <h2 id="profit-table-title">Profit per item</h2>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="profit-sort">Sort by</label>
            <select id="profit-sort" value={sort} onChange={(e) => setSort(e.target.value as ProfitSort)}>
              {SORTS.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
          </div>
        </div>
        {rows.length === 0 ? (
          <p className="muted">No closed sales in this period.</p>
        ) : (
          <div className="admin-table-scroll" role="region" aria-label="Profit per item" tabIndex={0}>
            <table className="table">
              <thead>
                <tr>
                  <th>Item</th>
                  <th>Qty</th>
                  <th>Sales</th>
                  <th>Cost each</th>
                  <th>Food cost</th>
                  <th>Profit</th>
                  <th>Margin</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={`${r.menu_item_id}:${r.variant_id ?? ""}`}>
                    <td>{profitRowName(r)}</td>
                    <td>{Number(r.quantity)}</td>
                    <td>{formatMoney(cur, r.revenue)}</td>
                    {r.cost_status === "ok" ? (
                      <>
                        <td>{formatMoney(cur, r.unit_cost ?? "0")}</td>
                        <td>{formatMoney(cur, r.cost ?? "0")}</td>
                        <td>{formatMoney(cur, r.profit ?? "0")}</td>
                        <td>{r.margin_pct === null ? "—" : `${Number(r.margin_pct)}%`}</td>
                      </>
                    ) : (
                      <td colSpan={4}>
                        <span className="admin-status" data-status="reserved">
                          {r.cost_status === "no_recipe" ? "No recipe" : "Cost missing"}
                        </span>{" "}
                        {r.cost_status === "missing_cost" && r.missing_costs.length ? (
                          <span className="muted">no cost for {r.missing_costs.join(", ")}</span>
                        ) : null}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
