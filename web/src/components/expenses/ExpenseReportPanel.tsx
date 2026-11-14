"use client";

import "@/styles/expenses.css";

import { useCallback, useEffect, useState } from "react";

import { DateRangePicker } from "@/components/DateRangePicker";
import { AdminAction } from "@/components/admin/AdminAction";
import { expenseErrorText } from "@/components/expenses/ExpenseBook";
import { apiDownload } from "@/lib/admin/api";
import type { RangePresetKey } from "@/lib/dateRange";
import { formatBusinessDate } from "@/lib/datetime";
import { saveBlob } from "@/lib/download";
import {
  EXPENSES_BASE,
  leftSummary,
  paidToRows,
  reportCsvName,
  reportQuery,
  typeBars,
  type ExpenseApi,
  type ExpenseReport,
} from "@/lib/expenses";
import { formatCurrency } from "@/lib/money";

const RANGES: RangePresetKey[] = [
  "today",
  "yesterday",
  "this_week",
  "last_week",
  "last_7",
  "this_month",
  "last_month",
  "last_30",
];

export type BranchOpt = { id: string; code: string; name: string; is_default?: boolean };

/** Bars by type + Sales − Expenses = Left (the approved "This month by type" card). */
export function MonthByType({ report, title }: { report: ExpenseReport; title: string }) {
  const cur = report.currency_code;
  const bars = typeBars(report.by_type);
  const sum = leftSummary(report);
  return (
    <section className="exp-card" aria-label={title}>
      <h3>{title}</h3>
      {bars.length === 0 ? (
        <p className="exp-hint">No expenses in these dates.</p>
      ) : (
        <div className="exp-bars">
          {bars.map((b) => (
            <div className="exp-bar" key={b.key}>
              <span className="exp-bar-name">
                {b.name}
                {b.nameMl ? <small lang="ml">{b.nameMl}</small> : null}
              </span>
              <div className="track" aria-hidden="true">
                <div className="fill" style={{ width: `${b.pct}%` }} />
              </div>
              <span className="v">{formatCurrency(b.total, cur)}</span>
            </div>
          ))}
        </div>
      )}
      <div className="exp-sum">
        <div>
          <span>Sales</span>
          <b>{formatCurrency(sum.sales, cur)}</b>
        </div>
        <div>
          <span>Expenses</span>
          <b>{formatCurrency(sum.expenses, cur)}</b>
        </div>
        <div className={sum.negative ? "is-negative" : undefined}>
          <span>Left</span>
          <b>{formatCurrency(sum.left, cur)}</b>
        </div>
      </div>
      <p className="exp-note">
        Sales are the same figure as Reports (closed bills − refunds).
        {report.includes_salary ? "" : " Salary is not included."} Cash expenses also lower the expected cash in Day
        close automatically.
      </p>
    </section>
  );
}

/** The approved "By supplier" card: by paid-to, most money first. */
export function ByPaidTo({ report, title }: { report: ExpenseReport; title: string }) {
  const rows = paidToRows(report.by_paid_to);
  return (
    <section className="exp-card" aria-label={title}>
      <h3>{title}</h3>
      {rows.length === 0 ? <p className="exp-hint">No expenses in these dates.</p> : null}
      <div className="exp-list">
        {rows.map((r) => (
          <div className="exp-item" key={r.label}>
            <span className="exp-item-title" style={r.blank ? { color: "var(--exp-muted)" } : undefined}>
              {r.label}
              <span className="exp-item-meta"> · {r.count}×</span>
            </span>
            <span className="exp-amt">{formatCurrency(r.total, report.currency_code)}</span>
          </div>
        ))}
      </div>
    </section>
  );
}

/**
 * Admin › Expenses › Report (owner / manager; expenses.md § GET report/): date range presets
 * like Reports, branch picker when Branches is on, totals by method, cancelled count, bars by
 * type, Sales − Expenses = Left, by paid-to, and the server's CSV.
 */
export function ExpenseReportPanel({
  client,
  today,
  branches,
}: {
  client: ExpenseApi;
  today: string;
  /** Branches to pick from; empty = no picker (Branches off or one branch). */
  branches: BranchOpt[];
}) {
  const [range, setRange] = useState({ from: `${today.slice(0, 8)}01`, to: today });
  const [branch, setBranch] = useState("all");
  const [report, setReport] = useState<ExpenseReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [csvBusy, setCsvBusy] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setReport(await client.call<ExpenseReport>(`${EXPENSES_BASE}report/?${reportQuery(range.from, range.to, branch)}`));
      setError(null);
    } catch (err) {
      setError(expenseErrorText(err, "Could not load the expenses report"));
    } finally {
      setLoading(false);
    }
  }, [client, range.from, range.to, branch]);

  useEffect(() => {
    void load();
  }, [load]);

  async function downloadCsv() {
    setCsvBusy(true);
    try {
      const file = await apiDownload(`${EXPENSES_BASE}report/?${reportQuery(range.from, range.to, branch)}&format=csv`);
      saveBlob(file.blob, file.filename || reportCsvName(range.from, range.to));
    } catch (err) {
      setError(expenseErrorText(err, "Could not download the CSV"));
    } finally {
      setCsvBusy(false);
    }
  }

  const cur = report?.currency_code || "INR";
  return (
    <div className="exp">
      <section className="panel">
        <div className="exp-toolbar">
          <div>
            <h2 style={{ margin: 0 }}>Expenses report</h2>
            <p className="muted" style={{ margin: 0 }}>
              {report
                ? report.date_from === report.date_to
                  ? formatBusinessDate(report.date_from)
                  : `${formatBusinessDate(report.date_from)} – ${formatBusinessDate(report.date_to)}`
                : "Max 93 days."}
              {report ? ` · ${report.branch_scope === "branch" && report.branch ? report.branch.name : "All branches"}` : ""}
            </p>
          </div>
          <div className="exp-toolbar-tools">
            {branches.length > 1 ? (
              <div className="field" style={{ marginBottom: 0 }}>
                <label htmlFor="exp-branch">Branch</label>
                <select id="exp-branch" value={branch} disabled={loading} onChange={(e) => setBranch(e.target.value)}>
                  <option value="all">All branches</option>
                  {branches.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name}
                    </option>
                  ))}
                </select>
              </div>
            ) : null}
            <div className="field" style={{ marginBottom: 0 }}>
              <span className="field-label" id="exp-dates">
                Dates
              </span>
              <DateRangePicker
                value={range}
                presets={RANGES}
                labelledBy="exp-dates"
                disabled={loading}
                onChange={(r) => setRange({ from: r.from || today, to: r.to || r.from || today })}
              />
            </div>
            <AdminAction
              type="button"
              className="btn btn-primary"
              icon="download"
              label={csvBusy ? "Downloading…" : "Download CSV"}
              showLabel
              disabled={csvBusy || !report}
              onClick={() => void downloadCsv()}
            />
          </div>
        </div>
        {error ? (
          <div className="error" role="alert" style={{ marginTop: "0.75rem" }}>
            {error}{" "}
            <button type="button" className="btn btn-ghost" onClick={() => void load()}>
              Try again
            </button>
          </div>
        ) : null}
      </section>

      {loading && !report ? <p className="muted">Loading report…</p> : null}

      {report ? (
        <>
          <section className="exp-card" style={{ marginTop: 14 }} aria-label="Totals">
            <div className="exp-stats">
              <div>
                <span>Total paid out</span>
                <b>{formatCurrency(report.total, cur)}</b>
              </div>
              <div>
                <span>Entries</span>
                <b>{report.count}</b>
              </div>
              <div>
                <span>Cash</span>
                <b>{formatCurrency(report.by_method.cash, cur)}</b>
              </div>
              <div>
                <span>UPI</span>
                <b>{formatCurrency(report.by_method.upi, cur)}</b>
              </div>
              <div>
                <span>Cancelled</span>
                <b>
                  {report.cancelled_count}
                  {report.cancelled_count ? ` · ${formatCurrency(report.cancelled_total, cur)}` : ""}
                </b>
              </div>
            </div>
            {!report.includes_salary ? <p className="exp-note">Salary is left out (owner only).</p> : null}
          </section>
          <div className="exp-grid" style={{ marginTop: 14 }}>
            <MonthByType report={report} title="By type" />
            <ByPaidTo report={report} title="By supplier / paid to" />
          </div>
        </>
      ) : null}
    </div>
  );
}

/** Book tab side card: this month by type (owner / manager). Quietly hidden on an error. */
export function ThisMonthCard({ client, today }: { client: ExpenseApi; today: string }) {
  const [report, setReport] = useState<ExpenseReport | null>(null);
  useEffect(() => {
    let live = true;
    client
      .call<ExpenseReport>(`${EXPENSES_BASE}report/?${reportQuery(`${today.slice(0, 8)}01`, today, "all")}`)
      .then((r) => {
        if (live) setReport(r);
      })
      .catch(() => {
        if (live) setReport(null);
      });
    return () => {
      live = false;
    };
  }, [client, today]);
  if (!report) return null;
  return (
    <>
      <MonthByType report={report} title="This month by type" />
      <ByPaidTo report={report} title="By supplier this month" />
    </>
  );
}
