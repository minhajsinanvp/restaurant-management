"use client";

import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { BillingWorkspace } from "@/components/admin/BillingWorkspace";
import { QuickBillPanel } from "@/components/admin/QuickBillPanel";
import { apiFetch } from "@/lib/api";
import { useIntervalPoll } from "@/lib/useIntervalPoll";
import "@/styles/admin-dashboard.css";
import "@/styles/admin-billing.css";
import "@/styles/order-composer.css";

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

const PIPELINE_CLASS: Record<string, string> = {
  OPEN: "",
  SENT: "is-kitchen",
  READY: "is-kitchen",
  TAKEN: "is-ready",
  SERVED: "is-bill",
};

const PAYMENT_CLASS: Record<string, string> = {
  UPI: "is-upi",
  CARD: "is-card",
};

type DashTab = "overview" | "billing";

function formatMoney(n: number) {
  return `₹${n.toLocaleString("en-IN")}`;
}

function hasOpenBilling(report: Report | null): boolean {
  if (!report) return false;
  const busy = report.table_summary?.busy ?? 0;
  const billing = report.table_summary?.billing ?? 0;
  return report.open_tables > 0 || busy + billing > 0;
}

function DashboardInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tabParam = searchParams.get("tab");
  const tableParam = searchParams.get("table");

  const [report, setReport] = useState<Report | null>(null);
  const [quickBill, setQuickBill] = useState(false);

  const load = useCallback(() => {
    return apiFetch<Report>("/reports/today").then(setReport);
  }, []);

  useIntervalPoll(load, 5000);

  // Default tab: Billing when floor has open bills; else Overview.
  // Only when URL has no explicit ?tab= (Dashboard click / deep link without tab).
  useEffect(() => {
    if (tabParam === "overview" || tabParam === "billing") return;
    if (tableParam) {
      const qs = new URLSearchParams({ tab: "billing", table: tableParam });
      router.replace(`/admin?${qs}`, { scroll: false });
      return;
    }
    if (!report) return;
    const next: DashTab = hasOpenBilling(report) ? "billing" : "overview";
    router.replace(next === "billing" ? "/admin?tab=billing" : "/admin?tab=overview", {
      scroll: false,
    });
  }, [report, tabParam, tableParam, router]);

  const tab: DashTab =
    tabParam === "billing" || (!!tableParam && tabParam !== "overview")
      ? "billing"
      : tabParam === "overview"
        ? "overview"
        : hasOpenBilling(report)
          ? "billing"
          : "overview";

  function setTab(next: DashTab) {
    const qs = new URLSearchParams();
    qs.set("tab", next);
    if (next === "billing" && tableParam) qs.set("table", tableParam);
    router.replace(`/admin?${qs}`, { scroll: false });
  }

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
    ["OPEN", "SENT", "READY", "TAKEN", "SERVED"].includes(s.status),
  );
  const maxPipeline = Math.max(...pipelineItems.map((s) => s.count), 1);

  return (
    <AdminGuard searchPlaceholder="Search tables, orders…">
      <div className="page-head">
        <div>
          <h1>Dashboard</h1>
          <p>
            {tab === "billing"
              ? "Close bills — tap a table to edit and mark paid"
              : `${todayLabel} — sales and floor analytics`}
          </p>
        </div>
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => setQuickBill(true)}
        >
          <span className="material-symbols-outlined" aria-hidden style={{ fontSize: 18 }}>
            point_of_sale
          </span>
          Quick bill
        </button>
      </div>

      <div className="dash-tabs" role="tablist" aria-label="Dashboard sections">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "overview"}
          className={`dash-tab${tab === "overview" ? " is-active" : ""}`}
          onClick={() => setTab("overview")}
        >
          <span className="material-symbols-outlined" aria-hidden>
            analytics
          </span>
          Overview
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "billing"}
          className={`dash-tab${tab === "billing" ? " is-active" : ""}`}
          onClick={() => setTab("billing")}
        >
          <span className="material-symbols-outlined" aria-hidden>
            payments
          </span>
          Billing
        </button>
      </div>

      {tab === "billing" ? (
        <BillingWorkspace embedded initialTableId={tableParam} />
      ) : (
        <>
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
        </>
      )}

      {quickBill ? (
        <QuickBillPanel
          open
          onClose={() => setQuickBill(false)}
          onDone={async () => {
            setQuickBill(false);
            await load();
          }}
        />
      ) : null}
    </AdminGuard>
  );
}

export default function DashboardPage() {
  return (
    <Suspense
      fallback={
        <AdminGuard>
          <p className="meta-line">Loading dashboard…</p>
        </AdminGuard>
      }
    >
      <DashboardInner />
    </Suspense>
  );
}
