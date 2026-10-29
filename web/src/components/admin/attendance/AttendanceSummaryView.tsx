"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { DateRangePicker } from "@/components/DateRangePicker";
import { ApiError } from "@/lib/admin/api";
import {
  dayGrid,
  dayRowLabel,
  defaultReportRange,
  downloadAttendanceCsv,
  fetchAttendanceReport,
  formatWorked,
  mergeStaffOptions,
  periodText,
  rangeProblem,
  rangeTotalsText,
  REPORT_MAX_DAYS,
  shiftText,
  shopNowHHMM,
  type AttendanceReport,
  type AttendanceReportRow,
  type ReportExport,
  type StaffOption,
} from "@/lib/attendanceReport";
import type { DateRange, RangePresetKey } from "@/lib/dateRange";
import { todayYmd } from "@/lib/datetime";
import { useOnline } from "@/lib/ui/useOnline";

import {
  AttendanceDayRow,
  AttendanceTable,
  BranchFilter,
  DownloadNote,
  StaffFilter,
  useBranches,
} from "./AttendanceTable";

import "@/styles/attendance.css";

/** Quick ranges that fit the 31-day limit. */
const SUMMARY_PRESETS: RangePresetKey[] = [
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
 * Attendance → Summary (staff-shifts.md § Attendance day view): a date range (up to 31 days),
 * one line per staff member with present / half day / absent / late / early days, working and
 * break hours and missed clock-outs, a total line; tap a name for that person's days. CSVs.
 */
export function AttendanceSummaryView({ enabled, idPrefix = "att-sum" }: { enabled: boolean; idPrefix?: string }) {
  const online = useOnline();
  const [range, setRange] = useState<DateRange>(() => defaultReportRange(todayYmd()));
  const [userId, setUserId] = useState("");
  const [branchId, setBranchId] = useState("");
  const branches = useBranches(enabled);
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
      setError(errorText(err, "Could not load the attendance summary"));
    } finally {
      if (gen === generation.current) setLoading(false);
    }
  }, [filter]);

  useEffect(() => {
    if (!enabled) return;
    void load();
  }, [enabled, load]);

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

  const rows = report?.staff ?? [];
  const canDownload = online && !problem && !downloading;
  const headId = `${idPrefix}-head`;
  const datesId = `${idPrefix}-dates`;

  return (
    <div className="att-page att-report">
      {!online ? (
        <p className="att-offline" role="status">
          You&rsquo;re offline. This shows what was last loaded; connect to load other dates or download.
        </p>
      ) : null}

      <section className="panel" aria-labelledby={headId}>
        <div className="admin-panel-head">
          <h2 id={headId}>Attendance summary</h2>
          <AdminAction
            className="btn btn-ghost"
            icon="refresh"
            label="Refresh summary"
            disabled={!online || loading || Boolean(problem)}
            onClick={() => void load()}
          />
          <p className="muted">
            Days and hours per staff member for salary. A shift counts on the day it started. Up to{" "}
            {REPORT_MAX_DAYS} days at a time.
          </p>
        </div>

        <div className="att-report-filters">
          <div className="field">
            <span className="field-label" id={datesId}>
              Dates
            </span>
            <DateRangePicker
              value={range}
              presets={SUMMARY_PRESETS}
              labelledBy={datesId}
              onChange={(r) => {
                setRange(r);
                setSelected(null);
              }}
            />
          </div>
          <StaffFilter
            id={`${idPrefix}-staff`}
            value={userId}
            options={staffOptions}
            onChange={(id) => {
              setUserId(id);
              setSelected(id || null);
            }}
          />
          <BranchFilter id={`${idPrefix}-branch`} value={branchId} branches={branches} onChange={setBranchId} />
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
          Daily: one line per staff member per day with punches. Summary: one line per staff member
          with totals. Both open in Excel.
        </p>
        <DownloadNote error={downloadError} note={downloadNote} />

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
          error ? (
            <p className="muted" role="status">
              Could not load the summary.
            </p>
          ) : (
            <AdminListSkeleton label="Loading the summary…" />
          )
        ) : rows.length === 0 ? (
          <AdminEmptyState
            icon="team"
            title="No staff to show"
            description="Add staff on the Staff page. Their fingerprint punches and POS clock in/out show here."
          />
        ) : (
          <>
            <p className="att-day-summary" aria-live="polite">
              <strong>{periodText(report.from, report.to)}:</strong> {rangeTotalsText(report.totals)}
              {loading ? " · updating…" : ""}
            </p>
            <div className="admin-table-region">
              <span className="admin-table-hint" aria-hidden="true">
                Scroll sideways to see all columns
              </span>
              <div className="admin-table-scroll" role="region" aria-label="Attendance summary" tabIndex={0}>
                <table className="table att-table att-summary-table">
                  <thead>
                    <tr>
                      <th scope="col">Staff</th>
                      <th scope="col" className="num">Present</th>
                      <th scope="col" className="num">Half days</th>
                      <th scope="col" className="num">Absent</th>
                      <th scope="col" className="num">Late</th>
                      <th scope="col" className="num">Early</th>
                      <th scope="col" className="num">Working</th>
                      <th scope="col" className="num">Break</th>
                      <th scope="col" className="num">Missed outs</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => (
                      <SummaryRow
                        key={r.user_id}
                        row={r}
                        selected={selected === r.user_id}
                        controls={`${idPrefix}-days`}
                        onOpen={() => {
                          focusGridNext.current = selected !== r.user_id;
                          setSelected((cur) => (cur === r.user_id ? null : r.user_id));
                        }}
                      />
                    ))}
                  </tbody>
                  <tfoot>
                    <tr>
                      <th scope="row">Total · {report.totals.staff_count} staff</th>
                      <td className="num">{report.totals.days_present}</td>
                      <td className="num">{report.totals.half_days}</td>
                      <td className="num">{report.totals.absent_days}</td>
                      <td className="num">{report.totals.late_days}</td>
                      <td className="num">{report.totals.early_days}</td>
                      <td className="num">{formatWorked(report.totals.worked_seconds)}</td>
                      <td className="num">{formatWorked(report.totals.break_seconds)}</td>
                      <td className="num">{report.totals.missed_punches}</td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            </div>
            <p className="att-hint">Present counts every day worked, half days included. Tap a name to see each day.</p>
          </>
        )}
      </section>

      {report && selectedRow && !problem ? (
        <PersonDays
          report={report}
          row={selectedRow}
          id={`${idPrefix}-days`}
          headRef={gridHeadRef}
          onClose={() => setSelected(null)}
        />
      ) : null}
    </div>
  );
}

function Count({ n, tone }: { n: number; tone: "warn" | "bad" }) {
  return n > 0 ? (
    <span className="att-badge" data-tone={tone}>
      {n}
    </span>
  ) : (
    <>0</>
  );
}

function SummaryRow({
  row,
  selected,
  controls,
  onOpen,
}: {
  row: AttendanceReportRow;
  selected: boolean;
  controls: string;
  onOpen: () => void;
}) {
  const shift = shiftText(row.work_start, row.work_end);
  return (
    <tr className={selected ? "is-selected" : undefined}>
      <th scope="row">
        <button
          type="button"
          className="att-expander"
          aria-expanded={selected}
          aria-controls={controls}
          onClick={onOpen}
        >
          <span className="att-chevron" aria-hidden="true">
            ▸
          </span>
          <span className="att-expander-text">{row.username}</span>
        </button>
        <span className="att-sub">
          {[row.role, shift, row.is_active ? "" : "inactive"].filter(Boolean).join(" · ")}
        </span>
      </th>
      <td className="num">{row.days_present}</td>
      <td className="num">{row.half_days}</td>
      <td className="num">
        <Count n={row.absent_days} tone="bad" />
      </td>
      <td className="num">
        <Count n={row.late_days} tone="warn" />
      </td>
      <td className="num">
        <Count n={row.early_days} tone="warn" />
      </td>
      <td className="num">{formatWorked(row.worked_seconds)}</td>
      <td className="num">{row.break_seconds > 0 ? formatWorked(row.break_seconds) : "—"}</td>
      <td className="num">
        <Count n={row.missed_punches} tone="bad" />
      </td>
    </tr>
  );
}

/** One person's days in the range (every date; days they weren't expected are faint). */
function PersonDays({
  report,
  row,
  id,
  headRef,
  onClose,
}: {
  report: AttendanceReport;
  row: AttendanceReportRow;
  id: string;
  headRef: RefObject<HTMLHeadingElement | null>;
  onClose: () => void;
}) {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const grid = dayGrid(report, row);
  const nowHHMM = shopNowHHMM();
  const shift = shiftText(row.work_start, row.work_end);
  return (
    <section className="panel" id={id} aria-labelledby={`${id}-head`}>
      <div className="admin-panel-head">
        <h2 id={`${id}-head`} ref={headRef} tabIndex={-1} className="att-focus-head">
          {row.username} · each day
        </h2>
        <AdminAction className="btn btn-ghost" icon="close" label="Close day list" onClick={onClose} />
        <p className="muted">
          {periodText(report.from, report.to)} · present {row.days_present} · {formatWorked(row.worked_seconds)}
          {shift ? ` · shift ${shift}` : ""}
          {row.device_user_id ? ` · device ID ${row.device_user_id}` : ""}
        </p>
      </div>
      <AttendanceTable label={`Days for ${row.username}`} firstColumn="Date">
        {grid.map(({ date, day }) => (
          <AttendanceDayRow
            key={date}
            rowId={`${id}-${date}`}
            label={dayRowLabel(date)}
            day={day}
            today={report.today}
            nowHHMM={nowHHMM}
            expanded={!!expanded[date]}
            onToggle={() => setExpanded((e) => ({ ...e, [date]: !e[date] }))}
          />
        ))}
      </AttendanceTable>
    </section>
  );
}
