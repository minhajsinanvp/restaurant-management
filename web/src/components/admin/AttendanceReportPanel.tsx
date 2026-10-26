"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { DateRangePicker } from "@/components/DateRangePicker";
import { api, ApiError } from "@/lib/admin/api";
import {
  dayChips,
  dayGrid,
  defaultReportRange,
  downloadAttendanceCsv,
  fetchAttendanceReport,
  formatWorked,
  hhmmTo12h,
  mergeStaffOptions,
  periodText,
  rangeProblem,
  REPORT_MAX_DAYS,
  reportTotals,
  type AttendanceReport,
  type AttendanceReportRow,
  type ReportExport,
  type StaffOption,
} from "@/lib/attendanceReport";
import type { DateRange, RangePresetKey } from "@/lib/dateRange";
import { formatBusinessDate, todayYmd } from "@/lib/datetime";
import { useOnline } from "@/lib/ui/useOnline";

import "@/styles/attendance.css";

type BranchOption = { id: string; code: string; name: string; is_default?: boolean };

/** Quick ranges that fit the 31-day limit. */
const REPORT_PRESETS: RangePresetKey[] = [
  "today",
  "yesterday",
  "this_week",
  "last_week",
  "last_7",
  "this_month",
  "last_month",
  "last_30",
];

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

/**
 * Admin → Staff shifts → Attendance report (staff-shifts.md § Attendance report): who worked
 * which days and how many hours, from POS clock in/out and fingerprint shifts. Summary table
 * per staff member; tap a name for the day grid. CSV downloads for salary.
 */
export function AttendanceReportPanel({ enabled }: { enabled: boolean }) {
  const online = useOnline();
  const [range, setRange] = useState<DateRange>(() => defaultReportRange(todayYmd()));
  const [userId, setUserId] = useState("");
  const [branchId, setBranchId] = useState("");
  const [branches, setBranches] = useState<BranchOption[]>([]);
  const [staffOptions, setStaffOptions] = useState<StaffOption[]>([]);
  const [report, setReport] = useState<AttendanceReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [downloading, setDownloading] = useState<ReportExport | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [downloadNote, setDownloadNote] = useState<string | null>(null);
  const generation = useRef(0);
  const gridHeadRef = useRef<HTMLHeadingElement>(null);

  const problem = rangeProblem(range);
  const filter = useMemo(
    () => ({ from: range.from, to: range.to, user: userId, branch: branchId }),
    [range.from, range.to, userId, branchId],
  );

  const load = useCallback(async () => {
    if (rangeProblem(filter)) return;
    generation.current += 1;
    const gen = generation.current;
    setLoading(true);
    try {
      const data = await fetchAttendanceReport(filter);
      if (gen !== generation.current) return;
      setReport(data);
      setError(null);
      if (!filter.user) setStaffOptions((prev) => mergeStaffOptions(prev, data.staff));
    } catch (err) {
      if (gen !== generation.current) return;
      setError(errorText(err, "Could not load the attendance report"));
    } finally {
      if (gen === generation.current) setLoading(false);
    }
  }, [filter]);

  useEffect(() => {
    if (!enabled) return;
    void load();
  }, [enabled, load]);

  useEffect(() => {
    if (!enabled) return;
    // Branch picker only; a failure hides it (single-branch behaviour).
    api<BranchOption[]>("/branches/")
      .then(setBranches)
      .catch(() => setBranches([]));
  }, [enabled]);

  const selectedRow = report?.staff.find((r) => r.user_id === selected) ?? null;

  /** Set when a name in the table opens the day list, so focus follows it down. */
  const focusGridNext = useRef(false);
  useEffect(() => {
    if (selected && focusGridNext.current) gridHeadRef.current?.focus();
    focusGridNext.current = false;
  }, [selected]);

  async function download(kind: ReportExport) {
    if (problem) return;
    setDownloading(kind);
    setDownloadError(null);
    setDownloadNote(null);
    try {
      const name = await downloadAttendanceCsv(filter, kind);
      setDownloadNote(`Downloaded ${name}.`);
    } catch (err) {
      setDownloadError(errorText(err, "Could not download the CSV"));
    } finally {
      setDownloading(null);
    }
  }

  const totals = report ? reportTotals(report) : null;
  const showBranch = branches.length > 1;
  const rows = report?.staff ?? [];
  const canDownload = online && !problem && !downloading;

  return (
    <div className="att-page att-report">
      {!online ? (
        <p className="att-offline" role="status">
          You&rsquo;re offline. This shows what was last loaded; connect to load other dates or
          download.
        </p>
      ) : null}

      <section className="panel" aria-labelledby="att-report-head">
        <div className="admin-panel-head">
          <h2 id="att-report-head">Attendance report</h2>
          <AdminAction
            className="btn btn-ghost"
            icon="refresh"
            label="Refresh report"
            disabled={!online || loading || Boolean(problem)}
            onClick={() => void load()}
          />
          <p className="muted">
            Days and hours each staff member worked, from POS clock in/out and fingerprint
            punches. A shift counts on the day it started. Up to {REPORT_MAX_DAYS} days at a time.
          </p>
        </div>

        <div className="att-report-filters">
          <div className="field">
            <span className="field-label" id="att-report-dates">
              Dates
            </span>
            <DateRangePicker
              value={range}
              presets={REPORT_PRESETS}
              labelledBy="att-report-dates"
              onChange={(r) => {
                setRange(r);
                setSelected(null);
              }}
            />
          </div>
          <div className="field">
            <label htmlFor="att-report-staff">Staff</label>
            <select
              id="att-report-staff"
              value={userId}
              onChange={(e) => {
                setUserId(e.target.value);
                setSelected(e.target.value || null);
              }}
            >
              <option value="">Everyone</option>
              {staffOptions.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.username}
                </option>
              ))}
            </select>
          </div>
          {showBranch ? (
            <div className="field">
              <label htmlFor="att-report-branch">Branch</label>
              <select id="att-report-branch" value={branchId} onChange={(e) => setBranchId(e.target.value)}>
                <option value="">All branches</option>
                {branches.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name || b.code}
                    {b.is_default ? " (default)" : ""}
                  </option>
                ))}
              </select>
            </div>
          ) : null}
        </div>

        <div className="att-actions att-report-downloads">
          <AdminAction
            className="btn btn-primary"
            icon="download"
            label={downloading === "daily" ? "Downloading…" : "Download daily CSV"}
            showLabel
            disabled={!canDownload}
            onClick={() => void download("daily")}
          />
          <AdminAction
            className="btn btn-ghost"
            icon="download"
            label={downloading === "summary" ? "Downloading…" : "Download summary CSV"}
            showLabel
            disabled={!canDownload}
            onClick={() => void download("summary")}
          />
        </div>
        <p className="att-hint">
          Daily: one line per staff member per day worked. Summary: one line per staff member
          with total days and hours. Both open in Excel.
        </p>
        <div aria-live="polite">
          {downloadError ? (
            <div className="error" role="alert">
              {downloadError}
            </div>
          ) : downloadNote ? (
            <p className="att-hint">{downloadNote}</p>
          ) : null}
        </div>

        {problem ? (
          <p className="att-range-note" role="alert">
            {problem}
          </p>
        ) : null}

        {error ? (
          <div className="error" role="alert">
            {error}
          </div>
        ) : null}

        {problem ? null : !report ? (
          <p className="muted" role="status">
            {error ? "Could not load the report." : "Loading attendance…"}
          </p>
        ) : rows.length === 0 ? (
          <AdminEmptyState
            icon="team"
            title="No staff to show"
            description="Add staff on the Staff page. Their clock in/out from POS or a fingerprint device shows here."
          />
        ) : (
          <>
            <p className="muted att-report-period" aria-live="polite">
              {periodText(report.from, report.to)}
              {report.timezone ? ` · times in ${report.timezone}` : ""}
              {loading ? " · updating…" : ""}
            </p>
            <div className="admin-table-region">
              <span className="admin-table-hint" aria-hidden="true">
                Scroll sideways to see all columns
              </span>
              <div className="admin-table-scroll" role="region" aria-label="Attendance summary" tabIndex={0}>
                <table className="table att-report-table">
                  <thead>
                    <tr>
                      <th scope="col">Staff</th>
                      <th scope="col">Role</th>
                      <th scope="col" className="num">Days present</th>
                      <th scope="col" className="num">Hours</th>
                      <th scope="col" className="num">Open shifts</th>
                      <th scope="col" className="num">Missed clock-outs</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => (
                      <SummaryRow
                        key={r.user_id}
                        row={r}
                        selected={selected === r.user_id}
                        onOpen={() => {
                          focusGridNext.current = selected !== r.user_id;
                          setSelected((cur) => (cur === r.user_id ? null : r.user_id));
                        }}
                      />
                    ))}
                  </tbody>
                  {totals ? (
                    <tfoot>
                      <tr>
                        <td>
                          Total · {totals.staffCount} staff
                        </td>
                        <td />
                        <td className="num">{totals.daysPresent}</td>
                        <td className="num">{formatWorked(totals.workedSeconds)}</td>
                        <td className="num">{totals.openShifts}</td>
                        <td className="num">{totals.missedPunches}</td>
                      </tr>
                    </tfoot>
                  ) : null}
                </table>
              </div>
            </div>
            <p className="att-hint">Tap a name to see each day.</p>
          </>
        )}
      </section>

      {report && selectedRow && !problem ? (
        <DayGridPanel
          report={report}
          row={selectedRow}
          headRef={gridHeadRef}
          onClose={() => setSelected(null)}
        />
      ) : null}
    </div>
  );
}

function SummaryRow({
  row,
  selected,
  onOpen,
}: {
  row: AttendanceReportRow;
  selected: boolean;
  onOpen: () => void;
}) {
  return (
    <tr className={selected ? "is-selected" : undefined}>
      <td>
        <button
          type="button"
          className="att-report-name"
          aria-expanded={selected}
          aria-controls="att-report-days"
          onClick={onOpen}
        >
          {row.username}
        </button>
        {!row.is_active ? (
          <span className="admin-staff-sub">
            <span className="admin-status" data-status="off">
              inactive
            </span>
          </span>
        ) : null}
      </td>
      <td>{row.role}</td>
      <td className="num">{row.days_present}</td>
      <td className="num">{formatWorked(row.worked_seconds)}</td>
      <td className="num">
        {row.open_shifts > 0 ? (
          <span className="att-badge" data-tone="warn">
            {row.open_shifts}
          </span>
        ) : (
          0
        )}
      </td>
      <td className="num">
        {row.missed_punches > 0 ? (
          <span className="att-badge" data-tone="bad">
            {row.missed_punches}
          </span>
        ) : (
          0
        )}
      </td>
    </tr>
  );
}

function DayGridPanel({
  report,
  row,
  headRef,
  onClose,
}: {
  report: AttendanceReport;
  row: AttendanceReportRow;
  headRef: RefObject<HTMLHeadingElement | null>;
  onClose: () => void;
}) {
  const grid = dayGrid(report, row);
  return (
    <section className="panel" id="att-report-days" aria-labelledby="att-report-days-head">
      <div className="admin-panel-head">
        <h2 id="att-report-days-head" ref={headRef} tabIndex={-1}>
          {row.username} · each day
        </h2>
        <AdminAction className="btn btn-ghost" icon="close" label="Close day list" onClick={onClose} />
        <p className="muted">
          {periodText(report.from, report.to)} · {row.days_present}{" "}
          {row.days_present === 1 ? "day" : "days"} · {formatWorked(row.worked_seconds)}
          {row.device_user_id ? ` · device ID ${row.device_user_id}` : ""}
        </p>
      </div>
      <div className="admin-table-region">
        <span className="admin-table-hint" aria-hidden="true">
          Scroll sideways to see all columns
        </span>
        <div
          className="admin-table-scroll"
          role="region"
          aria-label={`Days for ${row.username}`}
          tabIndex={0}
        >
          <table className="table att-report-table att-report-days">
            <thead>
              <tr>
                <th scope="col">Date</th>
                <th scope="col">First in</th>
                <th scope="col">Last out</th>
                <th scope="col" className="num">Hours</th>
                <th scope="col">Notes</th>
              </tr>
            </thead>
            <tbody>
              {grid.map(({ date, day }) =>
                day ? (
                  <tr key={date}>
                    <td>{formatBusinessDate(date)}</td>
                    <td>{hhmmTo12h(day.first_in)}</td>
                    <td>{hhmmTo12h(day.last_out)}</td>
                    <td className="num">{formatWorked(day.worked_seconds)}</td>
                    <td>
                      <span className="att-badges">
                        {dayChips(day).map((c) => (
                          <span key={c.label} className="att-badge" data-tone={c.tone}>
                            {c.label}
                          </span>
                        ))}
                      </span>
                    </td>
                  </tr>
                ) : (
                  <tr key={date} className="is-absent">
                    <td>{formatBusinessDate(date)}</td>
                    <td colSpan={4}>Absent</td>
                  </tr>
                ),
              )}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
