"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";
import "@/styles/admin-dashboard.css";

type Report = {
  revenue: number;
  order_count: number;
  avg_ticket: number;
  open_tables: number;
  print_jobs: number;
  active_pipeline: number;
  payments_by_method: { method: string; label: string; count: number; total: number }[];
  orders_by_status: { status: string; label: string; count: number }[];
  hourly_sales: { hour: number; label: string; revenue: number; orders: number }[];
  table_summary: { total: number; free: number; busy: number; billing: number };
};

type Table = { id: string; name: string; status: string };
type Order = {
  id: string;
  table_name: string;
  status: string;
  placed_at: string;
  items: { qty: number; unit_price: number }[];
};

const PIPELINE_CLASS: Record<string, string> = {
  OPEN: "",
  SENT: "is-kitchen",
  READY: "is-ready",
  SERVED: "is-bill",
};

const PAYMENT_CLASS: Record<string, string> = {
  UPI: "is-upi",
  CARD: "is-card",
};

const STATUS_BADGE: Record<string, string> = {
  OPEN: "badge-info",
  SENT: "badge-warn",
  READY: "badge-ok",
  SERVED: "badge-warn",
  PAID: "badge-ok",
  CANCELLED: "badge-bad",
};

function formatMoney(n: number) {
  return `₹${n.toLocaleString("en-IN")}`;
}

function orderTotal(items: Order["items"]) {
  return items.reduce((s, i) => s + i.unit_price * i.qty, 0);
}

export default function DashboardPage() {
  const [report, setReport] = useState<Report | null>(null);
  const [tables, setTables] = useState<Table[]>([]);
  const [orders, setOrders] = useState<Order[]>([]);

  useEffect(() => {
    Promise.all([
      apiFetch<Report>("/reports/today"),
      apiFetch<Paginated<Table> | Table[]>("/tables/"),
      apiFetch<Paginated<Order> | Order[]>("/orders/"),
    ]).then(([r, t, o]) => {
      setReport(r);
      setTables(unwrapList<Table>(t));
      setOrders(unwrapList<Order>(o).slice(0, 8));
    });
  }, []);

  const todayLabel = useMemo(
    () =>
      new Date().toLocaleDateString("en-IN", {
        weekday: "long",
        day: "numeric",
        month: "short",
      }),
    [],
  );

  const tableSummary = report?.table_summary;
  const occupiedPct = tableSummary?.total
    ? Math.round(((tableSummary.total - tableSummary.free) / tableSummary.total) * 100)
    : 0;

  const maxHourly = Math.max(...(report?.hourly_sales.map((h) => h.revenue) ?? [0]), 1);
  const maxPayment = Math.max(...(report?.payments_by_method.map((p) => p.total) ?? [0]), 1);
  const pipelineItems = (report?.orders_by_status ?? []).filter((s) =>
    ["OPEN", "SENT", "READY", "SERVED"].includes(s.status),
  );
  const maxPipeline = Math.max(...pipelineItems.map((s) => s.count), 1);

  const activeOrders = orders.filter((o) => !["PAID", "CANCELLED"].includes(o.status));

  return (
    <AdminGuard searchPlaceholder="Search tables, orders…">
      <div className="page-head">
        <div>
          <h1>Today&apos;s overview</h1>
          <p>{todayLabel} — sales, tables, and live orders at a glance</p>
        </div>
        <div className="page-actions">
          <Link className="btn btn-ghost" href="/admin/orders">
            <span className="material-symbols-outlined">receipt_long</span>
            Orders
          </Link>
          <Link className="btn btn-primary" href="/admin/billing">
            <span className="material-symbols-outlined">payments</span>
            Billing
          </Link>
        </div>
      </div>

      <div className="dash-kpi-row">
        <div className="dash-kpi">
          <div className="dash-kpi-head">
            <span className="dash-kpi-icon">
              <span className="material-symbols-outlined">currency_rupee</span>
            </span>
            <span className="dash-kpi-label">Today&apos;s sales</span>
          </div>
          <div className="dash-kpi-value is-money">{formatMoney(report?.revenue ?? 0)}</div>
          <div className="dash-kpi-hint">{report?.order_count ?? 0} bills closed</div>
        </div>
        <div className="dash-kpi">
          <div className="dash-kpi-head">
            <span className="dash-kpi-icon">
              <span className="material-symbols-outlined">receipt</span>
            </span>
            <span className="dash-kpi-label">Average bill</span>
          </div>
          <div className="dash-kpi-value">{formatMoney(report?.avg_ticket ?? 0)}</div>
          <div className="dash-kpi-hint">Per paid order</div>
        </div>
        <div className="dash-kpi">
          <div className="dash-kpi-head">
            <span className="dash-kpi-icon">
              <span className="material-symbols-outlined">table_restaurant</span>
            </span>
            <span className="dash-kpi-label">Tables in use</span>
          </div>
          <div className="dash-kpi-value">
            {(tableSummary?.total ?? 0) - (tableSummary?.free ?? 0)} / {tableSummary?.total ?? 0}
          </div>
          <div className="dash-kpi-hint">{occupiedPct}% occupied</div>
        </div>
        <div className="dash-kpi">
          <div className="dash-kpi-head">
            <span className="dash-kpi-icon">
              <span className="material-symbols-outlined">skillet</span>
            </span>
            <span className="dash-kpi-label">Active orders</span>
          </div>
          <div className="dash-kpi-value">{report?.active_pipeline ?? 0}</div>
          <div className="dash-kpi-hint">Kitchen to bill</div>
        </div>
        <div className="dash-kpi">
          <div className="dash-kpi-head">
            <span className="dash-kpi-icon">
              <span className="material-symbols-outlined">print</span>
            </span>
            <span className="dash-kpi-label">Orders placed</span>
          </div>
          <div className="dash-kpi-value">{report?.print_jobs ?? 0}</div>
          <div className="dash-kpi-hint">Since opening today</div>
        </div>
      </div>

      <div className="dash-grid">
        <section className="dash-panel">
          <div className="dash-panel-head">
            <div>
              <h2>Sales through the day</h2>
              <p>How much you earned each hour (paid bills)</p>
            </div>
          </div>
          <div className="dash-panel-body">
            {report?.hourly_sales.length ? (
              <div className="dash-bars">
                {report.hourly_sales.map((h) => {
                  const pct = Math.max(6, Math.round((h.revenue / maxHourly) * 100));
                  return (
                    <div key={h.hour} className="dash-bar-col" title={`${h.orders} orders · ${formatMoney(h.revenue)}`}>
                      <span className="dash-bar-value">{h.revenue >= 1000 ? `${Math.round(h.revenue / 1000)}k` : h.revenue}</span>
                      <div className="dash-bar-track">
                        <div className="dash-bar-fill" style={{ height: `${pct}%` }} />
                      </div>
                      <span className="dash-bar-label">{h.label}</span>
                    </div>
                  );
                })}
              </div>
            ) : (
              <p className="dash-empty">No paid bills yet today — chart will fill as you close tables.</p>
            )}
          </div>
        </section>

        <section className="dash-panel">
          <div className="dash-panel-head">
            <div>
              <h2>Table occupancy</h2>
              <p>Free, busy, and billing right now</p>
            </div>
          </div>
          <div className="dash-panel-body">
            <div className="dash-occupy">
              <div className="dash-ring" style={{ "--pct": occupiedPct } as React.CSSProperties}>
                <div className="dash-ring-center">
                  <strong>{occupiedPct}%</strong>
                  <span>in use</span>
                </div>
              </div>
              <div className="dash-occupy-legend">
                <div className="dash-legend-item">
                  <span className="dash-legend-left">
                    <span className="dash-legend-dot is-free" />
                    Free
                  </span>
                  <strong>{tableSummary?.free ?? 0}</strong>
                </div>
                <div className="dash-legend-item">
                  <span className="dash-legend-left">
                    <span className="dash-legend-dot is-busy" />
                    Seated / ordering
                  </span>
                  <strong>{tableSummary?.busy ?? 0}</strong>
                </div>
                <div className="dash-legend-item">
                  <span className="dash-legend-left">
                    <span className="dash-legend-dot is-bill" />
                    Waiting for bill
                  </span>
                  <strong>{tableSummary?.billing ?? 0}</strong>
                </div>
              </div>
            </div>
          </div>
        </section>
      </div>

      <div className="dash-grid-bottom">
        <section className="dash-panel">
          <div className="dash-panel-head">
            <div>
              <h2>How customers paid</h2>
              <p>Today&apos;s payment split</p>
            </div>
          </div>
          <div className="dash-panel-body">
            {report?.payments_by_method.length ? (
              <div className="dash-hbars">
                {report.payments_by_method.map((p) => (
                  <div key={p.method} className="dash-hbar-row">
                    <span className="dash-hbar-label">{p.label}</span>
                    <div className="dash-hbar-track">
                      <div
                        className={`dash-hbar-fill ${PAYMENT_CLASS[p.method] ?? ""}`}
                        style={{ width: `${Math.max(4, Math.round((p.total / maxPayment) * 100))}%` }}
                      />
                    </div>
                    <span className="dash-hbar-amount">
                      {formatMoney(p.total)} · {p.count}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="dash-empty">No payments recorded yet today.</p>
            )}
          </div>
        </section>

        <section className="dash-panel">
          <div className="dash-panel-head">
            <div>
              <h2>Order pipeline</h2>
              <p>Where today&apos;s orders are right now</p>
            </div>
          </div>
          <div className="dash-panel-body">
            {pipelineItems.some((s) => s.count > 0) ? (
              <div className="dash-pipeline">
                {pipelineItems.map((s) => (
                  <div key={s.status}>
                    <div className="dash-pipe-row">
                      <span className="dash-pipe-label">{s.label}</span>
                      <span className="dash-pipe-count">{s.count}</span>
                    </div>
                    <div className="dash-pipe-track">
                      <div
                        className={`dash-pipe-fill ${PIPELINE_CLASS[s.status] ?? ""}`}
                        style={{ width: `${Math.max(s.count ? 8 : 0, Math.round((s.count / maxPipeline) * 100))}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="dash-empty">No active orders — all clear in the kitchen.</p>
            )}
          </div>
        </section>
      </div>

      <div className="dash-grid-bottom" style={{ marginTop: 14 }}>
        <section className="dash-panel">
          <div className="dash-panel-head">
            <div>
              <h2>Live floor</h2>
              <p>Tap a table in Tables to manage</p>
            </div>
            <Link className="btn btn-ghost" href="/admin/tables">Manage</Link>
          </div>
          <div className="dash-panel-body">
            {tables.length ? (
              <div className="dash-floor-compact">
                {tables.map((t) => (
                  <div
                    key={t.id}
                    className={`floor-tile ${
                      t.status === "FREE" ? "is-free" : t.status === "BILLING" ? "is-bill" : "is-busy"
                    }`}
                  >
                    <strong>{t.name}</strong>
                    <small>
                      {t.status === "FREE" ? "Free" : t.status === "BILLING" ? "Bill" : "Busy"}
                    </small>
                  </div>
                ))}
              </div>
            ) : (
              <p className="dash-empty">No tables set up yet.</p>
            )}
          </div>
        </section>

        <section className="dash-panel dash-recent">
          <div className="dash-panel-head">
            <div>
              <h2>Recent orders</h2>
              <p>{activeOrders.length} active · {orders.length} shown</p>
            </div>
            <Link className="btn btn-ghost" href="/admin/orders">View all</Link>
          </div>
          <div className="dash-panel-body" style={{ padding: 0 }}>
            {orders.length ? (
              <div className="table-wrap" style={{ border: "none", boxShadow: "none", borderRadius: 0 }}>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Table</th>
                      <th>Amount</th>
                      <th>Time</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {orders.map((o) => (
                      <tr key={o.id}>
                        <td className="mono">{o.table_name}</td>
                        <td>{formatMoney(orderTotal(o.items))}</td>
                        <td>
                          {new Date(o.placed_at).toLocaleTimeString("en-IN", {
                            hour: "numeric",
                            minute: "2-digit",
                          })}
                        </td>
                        <td>
                          <span className={`badge ${STATUS_BADGE[o.status] ?? ""}`}>
                            {o.status === "SENT" ? "Kitchen" : o.status === "SERVED" ? "Bill pending" : o.status}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="dash-empty">No orders yet today.</p>
            )}
          </div>
        </section>
      </div>
    </AdminGuard>
  );
}
