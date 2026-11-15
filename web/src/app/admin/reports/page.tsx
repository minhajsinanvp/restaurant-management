"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { businessTodayDate } from "@/lib/datetime";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminTabs } from "@/components/admin/AdminTabs";
import { ItemProfitPanel } from "@/components/admin/ItemProfitPanel";
import { PromotedItemsPanel } from "@/components/admin/PromotedItemsPanel";
import { SalesStatementSheet } from "@/components/admin/SalesStatement";
import { ServiceSpeedPanel } from "@/components/admin/ServiceSpeedPanel";
import { HourlySalesChart, ItemInsights, ReportCompare } from "@/components/admin/ReportInsights";
import { StaffSalesPanel } from "@/components/admin/StaffSalesPanel";
import { DateRangePicker } from "@/components/DateRangePicker";
import { api, ApiError } from "@/lib/admin/api";
import {
  formatMoney,
  reportPeriodLabel,
  type DayReport,
} from "@/lib/admin/dayReport";
import { fetchPromotedReport, type PromotedReport } from "@/lib/admin/promotedReport";
import {
  buildSalesStatement,
  readStatementPaper,
  saveStatementPaper,
  statementPrintBody,
  statementPrintMessage,
  type StatementPaper,
  type StatementPrintResult,
} from "@/lib/admin/salesStatement";
import {
  fetchStaffSales,
  staffReportMatches,
  staffSalesCsvRows,
  type StaffSalesReport,
} from "@/lib/admin/staffSales";
import type { RangePresetKey } from "@/lib/dateRange";
import { subtractMoney } from "@/lib/expenses";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { useTenantFeatures } from "@/lib/admin/useTenantFeatures";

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

/** CSV lines for the rows whose value the report has. */
function optionalCsvRows(rows: [string, string, string | number | undefined][]): string[] {
  return rows
    .filter((row): row is [string, string, string | number] => row[2] !== undefined)
    .map((row) => row.map(csvEscape).join(","));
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
    // Shifts / tables / low stock are left out of the report while their switch is off.
    ...optionalCsvRows([
      ["shifts", "started", report.shifts_started],
      ["shifts", "open_now", report.shifts_open_now],
      ["shifts", "hours", report.shift_hours],
    ]),
    ["floor", "open_orders", report.open_orders].map(csvEscape).join(","),
    ...optionalCsvRows([
      ["floor", "occupied_tables", report.occupied_tables],
      ["floor", "low_stock_count", report.low_stock_count],
      ["floor", "low_stock_sample", report.low_stock_sample?.join("; ")],
    ]),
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

/** Quick ranges of the report's date picker (a report always has dates: no "All dates"). */
const REPORT_RANGES: RangePresetKey[] = [
  "today",
  "yesterday",
  "this_week",
  "last_week",
  "last_7",
  "this_month",
  "last_month",
  "last_30",
];

export default function ReportsPage() {
  const router = useRouter();
  const session = useAdminSession();
  // Parts of the report that belong to another switch follow it (plan-modules.md): branch
  // selector (Branches), Profit per item (Stock), shifts (Shifts), tables / low stock lines.
  const shop = useTenantFeatures(session.ready && !!session.token);
  const branchesOn = shop.has("tenant.branches");
  const stockOn = shop.has("inventory.stock");
  const shiftsOn = shop.has("staff.shifts");
  const tablesOn = shop.has("tables.floor");
  // Service speed measures tables and the kitchen screen: a shop with neither has nothing in it.
  const speedOn = tablesOn || shop.has("orders.kds");
  const [report, setReport] = useState<DayReport | null>(null);
  const [branches, setBranches] = useState<BranchOpt[]>([]);
  const [branchFilter, setBranchFilter] = useState("all");
  /** Sales report or profit per item (reporting.md § UI). */
  const [pickedTab, setTab] = useState<"sales" | "profit" | "speed">("sales");
  const tab = (pickedTab === "profit" && !stockOn) || (pickedTab === "speed" && !speedOn) ? "sales" : pickedTab;
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  /** Staff panel (staff-sales.md): hidden on an older API that has no `/reporting/staff/`. */
  const [staffReport, setStaffReport] = useState<StaffSalesReport | null>(null);
  const [staffError, setStaffError] = useState<string | null>(null);
  const [staffMissing, setStaffMissing] = useState(false);
  /** Promoted items (promote-item.md § Report): hidden on an older API (403 / 404) or with none. */
  const [promotedReport, setPromotedReport] = useState<PromotedReport | null>(null);
  const [promotedError, setPromotedError] = useState<string | null>(null);
  /** Print sales statement preview (reporting.md § Print sales statement); ISO time it was opened. */
  const [printAt, setPrintAt] = useState<string | null>(null);
  /** 80 mm bill printer or A4 (§ Paper choice); last pick on this PC, read when the preview opens. */
  const [paper, setPaper] = useState<StatementPaper>("80mm");
  const pickPaper = (next: StatementPaper) => {
    setPaper(next);
    saveStatementPaper(next);
    setBillPrintNote(null);
  };
  /** Print on bill printer (§ Print on bill printer, print app 1.3.0). */
  const [billPrintBusy, setBillPrintBusy] = useState(false);
  const [billPrintNote, setBillPrintNote] = useState<{ tone: "ok" | "warn"; text: string } | null>(null);
  async function printOnBillPrinter() {
    if (!report || !printAt || billPrintBusy) return;
    setBillPrintBusy(true);
    setBillPrintNote(null);
    try {
      const result = await api<StatementPrintResult>("/reporting/statement/print/", {
        method: "POST",
        body: statementPrintBody(buildSalesStatement(report, printAt)),
      });
      setBillPrintNote(statementPrintMessage(result));
    } catch (err) {
      setBillPrintNote({
        tone: "warn",
        text: err instanceof ApiError ? err.message : "Could not reach MeelMate. Use Print now instead.",
      });
    } finally {
      setBillPrintBusy(false);
    }
  }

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
        // Same period / branch for all; a staff or promoted failure never hides the day report.
        const [data, staff, promoted] = await Promise.all([
          api<DayReport>(`/reporting/day/?${query}`),
          fetchStaffSales(api, query).then(
            (r) => ({ report: r, err: null }),
            (err: unknown) => ({ report: null, err }),
          ),
          fetchPromotedReport(api, query).then(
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
        setPromotedReport(promoted.report);
        setPromotedError(
          !promoted.err || (promoted.err instanceof ApiError && [403, 404].includes(promoted.err.status))
            ? null
            : promoted.err instanceof ApiError
              ? promoted.err.message
              : "Could not load promoted items",
        );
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
    <>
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
            {branchesOn ? (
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
            ) : null}
            <div className="field" style={{ marginBottom: 0 }}>
              <span className="field-label" id="report-dates">
                Dates
              </span>
              <DateRangePicker
                value={{ from: dateFrom, to: dateTo }}
                presets={REPORT_RANGES}
                labelledBy="report-dates"
                disabled={busy}
                getToday={businessTodayDate}
                onChange={(r) => applyRange(r.from, r.to)}
              />
            </div>
            <AdminAction
              type="button"
              className="btn btn-primary"
              disabled={busy || !report}
              onClick={() => report && downloadDayCsv(report, staffReport)}
              icon="download"
              label="Download CSV"
            />
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={busy || !report}
              onClick={() => {
                setPaper(readStatementPaper());
                setPrintAt(new Date().toISOString());
                setBillPrintNote(null);
              }}
              icon="print"
              label="Print"
              showLabel
            />
          </div>
        </div>
        {error ? <div className="error">{error}</div> : null}
      </section>

      {report && printAt ? (
        <section className="panel" aria-label="Sales statement preview">
          <div
            className="ss-preview-actions"
            style={{ justifyContent: "space-between", marginBottom: "0.75rem" }}
          >
            <h2 style={{ margin: 0 }}>Sales statement</h2>
            <div className="ss-preview-actions">
              {paper === "80mm" ? (
                <AdminAction
                  type="button"
                  className="btn btn-primary"
                  disabled={billPrintBusy}
                  onClick={() => void printOnBillPrinter()}
                  icon="print"
                  label={billPrintBusy ? "Sending…" : "Print on bill printer"}
                  showLabel
                />
              ) : null}
              <AdminAction
                type="button"
                className={paper === "80mm" ? "btn btn-ghost" : "btn btn-primary"}
                onClick={() => window.print()}
                icon="print"
                label="Print now"
                showLabel
              />
              <AdminAction
                type="button"
                className="btn btn-ghost"
                onClick={() => setPrintAt(null)}
                icon="close"
                label="Close"
                showLabel
              />
            </div>
          </div>
          <div
            className="ss-preview-actions"
            role="group"
            aria-label="Paper"
            style={{ marginBottom: "0.5rem" }}
          >
            <button
              type="button"
              className={paper === "80mm" ? "btn btn-primary ss-paper-btn" : "btn btn-ghost ss-paper-btn"}
              aria-pressed={paper === "80mm"}
              onClick={() => pickPaper("80mm")}
            >
              80 mm bill printer
            </button>
            <button
              type="button"
              className={paper === "a4" ? "btn btn-primary ss-paper-btn" : "btn btn-ghost ss-paper-btn"}
              aria-pressed={paper === "a4"}
              onClick={() => pickPaper("a4")}
            >
              A4 paper
            </button>
          </div>
          <p className="muted" style={{ marginTop: 0 }}>
            {paper === "a4"
              ? "Full A4 page. Pick the A4 printer in the print window."
              : "Narrow column for 80 mm bill paper. Print on bill printer sends it straight to the bill printer (print app 1.3.0 or newer); Print now opens the print window."}
          </p>
          {billPrintNote ? (
            <p
              className={billPrintNote.tone === "ok" ? "muted" : "error"}
              role={billPrintNote.tone === "ok" ? "status" : "alert"}
              style={{ marginTop: 0 }}
            >
              {billPrintNote.text}
            </p>
          ) : null}
          <SalesStatementSheet statement={buildSalesStatement(report, printAt)} paper={paper} />
        </section>
      ) : null}

      {/* Sales alone needs no tab bar (no Stock, no Tables, no Kitchen screen). */}
      {report && (stockOn || speedOn) ? (
        <AdminTabs
          className="report-tabs"
          label="Report"
          value={tab}
          onChange={setTab}
          tabs={[
            { id: "sales", label: "Sales" },
            ...(stockOn ? [{ id: "profit" as const, label: "Profit per item" }] : []),
            ...(speedOn ? [{ id: "speed" as const, label: "Service speed" }] : []),
          ]}
        />
      ) : null}

      {report && tab === "profit" ? (
        <ItemProfitPanel from={report.date_from} to={report.date_to} branch={branchFilter} />
      ) : null}

      {report && tab === "speed" ? (
        <ServiceSpeedPanel
          from={report.date_from}
          to={report.date_to}
          branch={branchFilter}
          currency={report.currency_code}
        />
      ) : null}

      {report && tab === "sales" ? (
        <>
          <ReportCompare report={report} />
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
                Open orders now: {report.open_orders}
                {tablesOn ? ` · Occupied tables now: ${report.occupied_tables ?? 0}` : ""}
              </p>
              {stockOn ? (
                <p className="muted" style={{ marginTop: "0.35rem", marginBottom: 0 }}>
                  Low stock now: {report.low_stock_count ?? 0}
                  {report.low_stock_sample?.length
                    ? ` · ${report.low_stock_sample.join(" · ")}`
                    : ""}
                </p>
              ) : null}
            </section>
          </div>

          {report.expenses ? (
            <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="report-expenses-h">
              <h2 id="report-expenses-h">Expenses</h2>
              <div className="stat-grid">
                <div>
                  <div className="stat-label">Paid out ({report.expenses.count})</div>
                  <div className="stat-value">{formatMoney(report.currency_code, report.expenses.total)}</div>
                </div>
                <div>
                  <div className="stat-label">Cash</div>
                  <div className="stat-value">{formatMoney(report.currency_code, report.expenses.by_method.cash)}</div>
                </div>
                <div>
                  <div className="stat-label">UPI</div>
                  <div className="stat-value">{formatMoney(report.currency_code, report.expenses.by_method.upi)}</div>
                </div>
                {report.net_sales_total != null ? (
                  <div>
                    <div className="stat-label">Sales − Expenses = Left</div>
                    <div className="stat-value">
                      {formatMoney(report.currency_code, subtractMoney(report.net_sales_total, report.expenses.total))}
                    </div>
                  </div>
                ) : null}
              </div>
              <p className="muted" style={{ marginTop: "0.85rem", marginBottom: 0 }}>
                {report.expenses.includes_salary ? "Salary included. " : "Salary not included. "}
                <Link href="/admin/expenses">Open the expenses book</Link>
              </p>
            </section>
          ) : null}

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
            {shiftsOn ? (
              <section className="panel">
                <h2>Shifts</h2>
                <div className="stat-grid">
                  <div>
                    <div className="stat-label">Started in range</div>
                    <div className="stat-value">{report.shifts_started ?? 0}</div>
                  </div>
                  <div>
                    <div className="stat-label">Hours (closed)</div>
                    <div className="stat-value">{report.shift_hours ?? "0"}</div>
                  </div>
                  <div>
                    <div className="stat-label">Open now</div>
                    <div className="stat-value">{report.shifts_open_now ?? 0}</div>
                  </div>
                </div>
              </section>
            ) : null}
          </div>

          {report.by_hour ? (
            <div style={{ marginTop: "1rem" }}>
              <HourlySalesChart rows={report.by_hour} currency={report.currency_code} />
            </div>
          ) : null}

          {report.slow_items || report.top_items.length > 0 ? (
            <ItemInsights report={report} />
          ) : (
            <section className="panel" style={{ marginTop: "1rem" }}>
              <h2>Top items</h2>
              <AdminEmptyState
                icon="reports"
                title="No closed sales"
                description="Pick another day or close tickets on POS to see top items."
              />
            </section>
          )}

          <PromotedItemsPanel report={promotedReport} error={promotedError} />

          {staffMissing ? null : (
            <StaffSalesPanel report={staffReport} loading={busy} error={staffError} />
          )}
        </>
      ) : null}
    </>
  );
}
