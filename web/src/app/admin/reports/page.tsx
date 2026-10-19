"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { AdminShell } from "@/components/admin/AdminShell";
import { StaffSalesPanel } from "@/components/admin/StaffSalesPanel";
import { api, ApiError } from "@/lib/admin/api";
import {
  formatMoney,
  reportPeriodLabel,
  type DayReport,
} from "@/lib/admin/dayReport";
import {
  fetchStaffSales,
  staffReportMatches,
  staffSalesCsvRows,
  type StaffSalesReport,
} from "@/lib/admin/staffSales";
import { addDaysYmd } from "@/lib/datetime";
import { useAdminSession } from "@/lib/admin/useAdminSession";

type BranchOpt = {
  id: string;
  code: string;
  name: string;
  is_default: boolean;
};

function csvEscape(value: string | number): string {
  const s = String(value);
  if (/[",\n]/.test(s)) return `"${s.replace(/"/g, '""')}"`;
  return s;
}

/** Day report CSV; the staff table is appended when it covers the same period and branch. */
function dayReportToCsv(report: DayReport, staff: StaffSalesReport | null = null): string {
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
  if (staff && staffReportMatches(staff, report)) {
    lines.push("", ...staffSalesCsvRows(staff).map((row) => row.map(csvEscape).join(",")));
  }
  return lines.join("\n") + "\n";
}

function downloadDayCsv(report: DayReport, staff: StaffSalesReport | null) {
  const blob = new Blob([dayReportToCsv(report, staff)], {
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

function monthStart(iso: string): string {
  return `${iso.slice(0, 7)}-01`;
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
  /** Staff panel (staff-sales.md): hidden on an older API that has no `/reporting/staff/`. */
  const [staffReport, setStaffReport] = useState<StaffSalesReport | null>(null);
  const [staffError, setStaffError] = useState<string | null>(null);
  const [staffMissing, setStaffMissing] = useState(false);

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
        const query = params.toString();
        // Same period / branch for both; a staff-report failure never hides the day report.
        const [data, staff] = await Promise.all([
          api<DayReport>(`/reporting/day/?${query}`),
          fetchStaffSales(api, query).then(
            (r) => ({ report: r, err: null }),
            (err: unknown) => ({ report: null, err }),
          ),
        ]);
        setReport(data);
        setDateFrom(data.date_from);
        setDateTo(data.date_to);
        setStaffReport(staff.report);
        if (staff.err instanceof ApiError && staff.err.status === 404) {
          setStaffMissing(true);
          setStaffError(null);
        } else if (staff.err) {
          setStaffMissing(false);
          setStaffError(
            staff.err instanceof ApiError ? staff.err.message : "Could not load staff sales",
          );
        } else {
          setStaffMissing(false);
          setStaffError(null);
        }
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
                const y = addDaysYmd(dateTo || dateFrom, -1);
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
                applyRange(addDaysYmd(end, -6), end);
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
              onClick={() => report && downloadDayCsv(report, staffReport)}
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
                {reportPeriodLabel(report)} · {report.timezone}
              </p>
              <div className="stat-grid">
                <div>
                  <div className="stat-label">Closed bills</div>
                  <div className="stat-value">{report.closed_invoices}</div>
                </div>
                <div>
                  <div className="stat-label">Sales total</div>
                  <div className="stat-value">
                    {formatMoney(report.currency_code, report.sales_total)}
                  </div>
                </div>
                <div>
                  <div className="stat-label">Tax</div>
                  <div className="stat-value">
                    {formatMoney(report.currency_code, report.tax_total)}
                  </div>
                </div>
                <div>
                  <div className="stat-label">Subtotal</div>
                  <div className="stat-value">
                    {formatMoney(report.currency_code, report.subtotal)}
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
                    {formatMoney(report.currency_code, report.payments_by_method.cash)}
                  </div>
                </div>
                <div>
                  <div className="stat-label">UPI</div>
                  <div className="stat-value">
                    {formatMoney(report.currency_code, report.payments_by_method.upi)}
                  </div>
                </div>
                <div>
                  <div className="stat-label">Card</div>
                  <div className="stat-value">
                    {formatMoney(report.currency_code, report.payments_by_method.card)}
                  </div>
                </div>
                <div>
                  <div className="stat-label">Tips</div>
                  <div className="stat-value">
                    {formatMoney(report.currency_code, report.tips_total)}
                  </div>
                </div>
                <div>
                  <div className="stat-label">Payments total</div>
                  <div className="stat-value">
                    {formatMoney(report.currency_code, report.payments_total)}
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
                          <td>{formatMoney(report.currency_code, row.revenue)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </section>

          {staffMissing ? null : (
            <StaffSalesPanel report={staffReport} loading={busy} error={staffError} />
          )}
        </>
      ) : null}
    </AdminShell>
  );
}
