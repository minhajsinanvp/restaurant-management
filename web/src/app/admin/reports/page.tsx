"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { AdminShell } from "@/components/admin/AdminShell";
import { api, ApiError } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";

type BranchOpt = {
  id: string;
  code: string;
  name: string;
  is_default: boolean;
};

type DayReport = {
  date: string;
  date_from: string;
  date_to: string;
  timezone: string;
  currency_code: string;
  branch: { id: string; code: string; name: string } | null;
  branch_scope: "all" | "branch";
  closed_invoices: number;
  sales_total: string;
  tax_total: string;
  subtotal: string;
  payments_by_method: { cash: string; upi: string; card: string };
  payments_total: string;
  tips_total: string;
  voids_count: number;
  voids_qty: string;
  shifts_started: number;
  shifts_open_now: number;
  shift_hours: string;
  open_orders: number;
  occupied_tables: number;
  low_stock_count: number;
  low_stock_sample: string[];
  top_items: { name: string; quantity: string; revenue: string }[];
};

function money(code: string, amount: string) {
  return `${code === "INR" ? "₹" : code + " "}${amount}`;
}

function csvEscape(value: string | number): string {
  const s = String(value);
  if (/[",\n]/.test(s)) return `"${s.replace(/"/g, '""')}"`;
  return s;
}

function dayReportToCsv(report: DayReport): string {
  const branchLabel =
    report.branch_scope === "branch" && report.branch
      ? `${report.branch.code} (${report.branch.name})`
      : "all";
  const lines: string[] = [
    ["section", "field", "value"].map(csvEscape).join(","),
    ["meta", "date_from", report.date_from].map(csvEscape).join(","),
    ["meta", "date_to", report.date_to].map(csvEscape).join(","),
    ["meta", "branch", branchLabel].map(csvEscape).join(","),
    ["meta", "timezone", report.timezone].map(csvEscape).join(","),
    ["meta", "currency", report.currency_code].map(csvEscape).join(","),
    ["sales", "closed_invoices", report.closed_invoices].map(csvEscape).join(","),
    ["sales", "sales_total", report.sales_total].map(csvEscape).join(","),
    ["sales", "tax_total", report.tax_total].map(csvEscape).join(","),
    ["sales", "subtotal", report.subtotal].map(csvEscape).join(","),
    ["payments", "cash", report.payments_by_method.cash].map(csvEscape).join(","),
    ["payments", "upi", report.payments_by_method.upi].map(csvEscape).join(","),
    ["payments", "card", report.payments_by_method.card].map(csvEscape).join(","),
    ["payments", "payments_total", report.payments_total].map(csvEscape).join(","),
    ["payments", "tips_total", report.tips_total].map(csvEscape).join(","),
    ["voids", "count", report.voids_count].map(csvEscape).join(","),
    ["voids", "qty", report.voids_qty].map(csvEscape).join(","),
    ["shifts", "started", report.shifts_started].map(csvEscape).join(","),
    ["shifts", "open_now", report.shifts_open_now].map(csvEscape).join(","),
    ["shifts", "hours", report.shift_hours].map(csvEscape).join(","),
    ["floor", "open_orders", report.open_orders].map(csvEscape).join(","),
    ["floor", "occupied_tables", report.occupied_tables].map(csvEscape).join(","),
    ["floor", "low_stock_count", report.low_stock_count].map(csvEscape).join(","),
    [
      "floor",
      "low_stock_sample",
      (report.low_stock_sample || []).join("; "),
    ].map(csvEscape).join(","),
    "",
    ["top_item", "quantity", "revenue"].map(csvEscape).join(","),
    ...report.top_items.map((item) =>
      [item.name, item.quantity, item.revenue].map(csvEscape).join(","),
    ),
  ];
  return lines.join("\n") + "\n";
}

function downloadDayCsv(report: DayReport) {
  const blob = new Blob([dayReportToCsv(report)], {
    type: "text/csv;charset=utf-8",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  const branchPart =
    report.branch_scope === "branch" && report.branch
      ? `-${report.branch.code}`
      : "";
  a.download =
    report.date_from === report.date_to
      ? `meelmate-day-${report.date_from}${branchPart}.csv`
      : `meelmate-report-${report.date_from}_${report.date_to}${branchPart}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

function shiftIsoDate(iso: string, deltaDays: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  dt.setUTCDate(dt.getUTCDate() + deltaDays);
  return dt.toISOString().slice(0, 10);
}

function monthStart(iso: string): string {
  return `${iso.slice(0, 7)}-01`;
}

function periodLabel(report: DayReport): string {
  const days =
    report.date_from === report.date_to
      ? report.date_from
      : `${report.date_from} → ${report.date_to}`;
  if (report.branch_scope === "branch" && report.branch) {
    return `${days} · ${report.branch.name}`;
  }
  return `${days} · all shops`;
}

export default function ReportsPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [report, setReport] = useState<DayReport | null>(null);
  const [branches, setBranches] = useState<BranchOpt[]>([]);
  const [branchFilter, setBranchFilter] = useState("all");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(
    async (from?: string, to?: string, branch: string = "all") => {
      setBusy(true);
      setError(null);
      try {
        const params = new URLSearchParams();
        if (from && to) {
          params.set("from", from);
          params.set("to", to);
        } else if (from) {
          params.set("from", from);
        } else if (to) {
          params.set("to", to);
        }
        params.set("branch", branch || "all");
        const data = await api<DayReport>(`/reporting/day/?${params.toString()}`);
        setReport(data);
        setDateFrom(data.date_from);
        setDateTo(data.date_to);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          router.replace("/admin/login");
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
      router.replace("/admin/login");
      return;
    }
    void (async () => {
      try {
        const list = await api<BranchOpt[]>("/branches/");
        setBranches(list);
      } catch {
        setBranches([]);
      }
      await load(undefined, undefined, "all");
    })();
  }, [load, router, session.ready, session.token]);

  function applyRange(from: string, to: string) {
    setDateFrom(from);
    setDateTo(to);
    void load(from, to, branchFilter);
  }

  function onBranchChange(next: string) {
    setBranchFilter(next);
    void load(dateFrom || undefined, dateTo || undefined, next);
  }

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
            <h2>Sales report</h2>
            <p className="muted" style={{ margin: 0 }}>
              Branch-aware closed sales, tips, voids, shifts. Max 93 days. Export CSV.
            </p>
          </div>
          <div style={{ display: "flex", gap: "0.5rem", alignItems: "end", flexWrap: "wrap" }}>
            <div className="field" style={{ marginBottom: 0 }}>
              <label htmlFor="branch">Branch</label>
              <select
                id="branch"
                value={branchFilter}
                disabled={busy}
                onChange={(e) => onBranchChange(e.target.value)}
              >
                <option value="all">All shops</option>
                {branches.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                    {b.is_default ? " (default)" : ""}
                  </option>
                ))}
              </select>
            </div>
            <div className="field" style={{ marginBottom: 0 }}>
              <label htmlFor="from">From</label>
              <div className="admin-date-control">
                <AdminIcon name="calendar" />
                <input
                  id="from"
                  type="date"
                  value={dateFrom}
                  disabled={busy}
                  onChange={(e) => {
                    const next = e.target.value;
                    setDateFrom(next);
                    if (next && dateTo) void load(next, dateTo, branchFilter);
                  }}
                />
              </div>
            </div>
            <div className="field" style={{ marginBottom: 0 }}>
              <label htmlFor="to">To</label>
              <div className="admin-date-control">
                <AdminIcon name="calendar" />
                <input
                  id="to"
                  type="date"
                  value={dateTo}
                  disabled={busy}
                  onChange={(e) => {
                    const next = e.target.value;
                    setDateTo(next);
                    if (dateFrom && next) void load(dateFrom, next, branchFilter);
                  }}
                />
              </div>
            </div>
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={busy}
              onClick={() => void load(undefined, undefined, branchFilter)}
              icon="calendar"
              label="Today"
              showLabel
            />
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={busy || !dateTo}
              onClick={() => {
                const y = shiftIsoDate(dateTo || dateFrom, -1);
                applyRange(y, y);
              }}
              icon="calendar"
              label="Yesterday"
              showLabel
            />
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={busy || !dateTo}
              onClick={() => {
                const end = dateTo || dateFrom;
                applyRange(shiftIsoDate(end, -6), end);
              }}
              icon="calendar"
              label="Last 7 days"
              showLabel
            />
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={busy || !dateTo}
              onClick={() => {
                const end = dateTo || dateFrom;
                applyRange(monthStart(end), end);
              }}
              icon="calendar"
              label="This month"
              showLabel
            />
            <AdminAction
              type="button"
              className="btn btn-primary"
              disabled={busy || !report}
              onClick={() => report && downloadDayCsv(report)}
              icon="download"
              label="Download CSV"
            />
          </div>
        </div>
        {error ? <div className="error">{error}</div> : null}
      </section>

      {report ? (
        <>
          <div className="grid-2" style={{ marginTop: "1rem" }}>
            <section className="panel">
              <h2>Sales</h2>
              <p className="muted">
                {periodLabel(report)} · {report.timezone}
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
                  <div className="stat-label">Tips</div>
                  <div className="stat-value">
                    {money(report.currency_code, report.tips_total)}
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
                Open orders now: {report.open_orders} · Occupied tables now:{" "}
                {report.occupied_tables}
              </p>
              <p className="muted" style={{ marginTop: "0.35rem", marginBottom: 0 }}>
                Low stock now: {report.low_stock_count}
                {report.low_stock_sample?.length
                  ? ` · ${report.low_stock_sample.join(" · ")}`
                  : ""}
              </p>
            </section>
          </div>

          <div className="grid-2" style={{ marginTop: "1rem" }}>
            <section className="panel">
              <h2>Voids</h2>
              <div className="stat-grid">
                <div>
                  <div className="stat-label">Voided lines</div>
                  <div className="stat-value">{report.voids_count}</div>
                </div>
                <div>
                  <div className="stat-label">Qty voided</div>
                  <div className="stat-value">{report.voids_qty}</div>
                </div>
              </div>
            </section>
            <section className="panel">
              <h2>Shifts</h2>
              <div className="stat-grid">
                <div>
                  <div className="stat-label">Started in range</div>
                  <div className="stat-value">{report.shifts_started}</div>
                </div>
                <div>
                  <div className="stat-label">Hours (closed)</div>
                  <div className="stat-value">{report.shift_hours}</div>
                </div>
                <div>
                  <div className="stat-label">Open now</div>
                  <div className="stat-value">{report.shifts_open_now}</div>
                </div>
              </div>
            </section>
          </div>

          <section className="panel" style={{ marginTop: "1rem" }}>
            <h2>Top items</h2>
            {report.top_items.length === 0 ? (
              <AdminEmptyState
                icon="reports"
                title="No closed sales"
                description="Pick another day or close tickets on POS to see top items."
              />
            ) : (
              <div className="admin-table-region">
                <span className="admin-table-hint" aria-hidden="true">Scroll horizontally to see all columns</span>
                <div className="admin-table-scroll" role="region" aria-label="Top items" tabIndex={0}>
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
                </div>
              </div>
            )}
          </section>
        </>
      ) : null}
    </AdminShell>
  );
}
