"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminShell } from "@/components/AdminShell";
import { api, ApiError } from "@/lib/api";
import { useAdminSession } from "@/lib/useAdminSession";

type DayReport = {
  date: string;
  timezone: string;
  currency_code: string;
  closed_invoices: number;
  sales_total: string;
  tax_total: string;
  subtotal: string;
  payments_by_method: { cash: string; upi: string; card: string };
  payments_total: string;
  open_orders: number;
  occupied_tables: number;
  top_items: { name: string; quantity: string; revenue: string }[];
};

function money(code: string, amount: string) {
  return `${code === "INR" ? "₹" : code + " "}${amount}`;
}

export default function ReportsPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [report, setReport] = useState<DayReport | null>(null);
  const [date, setDate] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(
    async (day?: string) => {
      setBusy(true);
      setError(null);
      try {
        const q = day ? `?date=${encodeURIComponent(day)}` : "";
        const data = await api<DayReport>(`/reporting/day/${q}`);
        setReport(data);
        if (!day) setDate(data.date);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          router.replace("/login");
          return;
        }
        setError(err instanceof ApiError ? err.message : "Load failed");
      } finally {
        setBusy(false);
      }
    },
    [router],
  );

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  return (
    <AdminShell>
      <section className="panel">
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            justifyContent: "space-between",
            gap: "0.75rem",
            alignItems: "end",
          }}
        >
          <div>
            <h1>Day report</h1>
            <p className="muted" style={{ margin: 0 }}>
              Closed sales in shop timezone. Screen only — no printer needed.
            </p>
          </div>
          <form
            style={{ display: "flex", gap: "0.5rem", alignItems: "end" }}
            onSubmit={(e) => {
              e.preventDefault();
              void load(date);
            }}
          >
            <div className="field" style={{ marginBottom: 0 }}>
              <label htmlFor="day">Date</label>
              <input
                id="day"
                type="date"
                value={date}
                onChange={(e) => setDate(e.target.value)}
              />
            </div>
            <button className="btn btn-primary" type="submit" disabled={busy}>
              Load
            </button>
          </form>
        </div>
        {error ? <div className="error">{error}</div> : null}
      </section>

      {report ? (
        <>
          <div className="grid-2" style={{ marginTop: "1rem" }}>
            <section className="panel">
              <h2>Sales</h2>
              <p className="muted">
                {report.date} · {report.timezone}
              </p>
              <div className="stat-grid">
                <div>
                  <div className="stat-label">Closed bills</div>
                  <div className="stat-value">{report.closed_invoices}</div>
                </div>
                <div>
                  <div className="stat-label">Sales total</div>
                  <div className="stat-value">
                    {money(report.currency_code, report.sales_total)}
                  </div>
                </div>
                <div>
                  <div className="stat-label">Tax</div>
                  <div className="stat-value">
                    {money(report.currency_code, report.tax_total)}
                  </div>
                </div>
                <div>
                  <div className="stat-label">Subtotal</div>
                  <div className="stat-value">
                    {money(report.currency_code, report.subtotal)}
                  </div>
                </div>
              </div>
            </section>

            <section className="panel">
              <h2>Payments</h2>
              <div className="stat-grid">
                <div>
                  <div className="stat-label">Cash</div>
                  <div className="stat-value">
                    {money(report.currency_code, report.payments_by_method.cash)}
                  </div>
                </div>
                <div>
                  <div className="stat-label">UPI</div>
                  <div className="stat-value">
                    {money(report.currency_code, report.payments_by_method.upi)}
                  </div>
                </div>
                <div>
                  <div className="stat-label">Card</div>
                  <div className="stat-value">
                    {money(report.currency_code, report.payments_by_method.card)}
                  </div>
                </div>
                <div>
                  <div className="stat-label">Payments total</div>
                  <div className="stat-value">
                    {money(report.currency_code, report.payments_total)}
                  </div>
                </div>
              </div>
              <p className="muted" style={{ marginTop: "0.85rem", marginBottom: 0 }}>
                Open orders: {report.open_orders} · Occupied tables:{" "}
                {report.occupied_tables}
              </p>
            </section>
          </div>

          <section className="panel" style={{ marginTop: "1rem" }}>
            <h2>Top items</h2>
            {report.top_items.length === 0 ? (
              <p className="muted">No closed sales this day.</p>
            ) : (
              <table className="table">
                <thead>
                  <tr>
                    <th>Item</th>
                    <th>Qty</th>
                    <th>Revenue</th>
                  </tr>
                </thead>
                <tbody>
                  {report.top_items.map((row) => (
                    <tr key={row.name}>
                      <td>{row.name}</td>
                      <td>{row.quantity}</td>
                      <td>{money(report.currency_code, row.revenue)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        </>
      ) : null}
    </AdminShell>
  );
}
