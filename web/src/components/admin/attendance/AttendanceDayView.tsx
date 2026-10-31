"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { DatePicker } from "@/components/DateRangePicker";
import { ApiError } from "@/lib/admin/api";
import { fetchRemovedShifts, restoreShift, type ShiftRow } from "@/lib/attendanceFix";
import {
  DAY_POLL_MS,
  dayCounts,
  dayCountsText,
  dayTableRows,
  downloadAttendanceCsv,
  fetchAttendanceReport,
  mergeStaffOptions,
  periodText,
  shiftText,
  shopNowHHMM,
  type AttendanceReport,
  type StaffOption,
} from "@/lib/attendanceReport";
import { addDaysYmd, formatTime, todayYmd } from "@/lib/datetime";
import { useOnline } from "@/lib/ui/useOnline";
import { usePolling } from "@/lib/ui/usePolling";

import {
  AttendanceDayRow,
  AttendanceTable,
  BranchFilter,
  DownloadNote,
  StaffFilter,
  useBranches,
} from "./AttendanceTable";
import { AttendanceToast, type AttendanceToastState } from "./AttendanceToast";
import { ShiftFixDrawer, type FixTarget } from "./ShiftFixDrawer";

import "@/styles/attendance.css";

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

/**
 * Attendance → Day (staff-shifts.md § Attendance day view): one date, every staff member with
 * first in, last out, working, break, total and status; a row opens to every punch and the day's
 * shifts with Edit / Remove / Add shift, plus "Add attendance" for anyone and "Removed on this
 * day" with Put back (§ Staff app attendance, requests and admin fixes). Refreshes every minute
 * while today is shown.
 */
export function AttendanceDayView({ enabled, idPrefix = "att-day" }: { enabled: boolean; idPrefix?: string }) {
  const online = useOnline();
  const [date, setDate] = useState(() => todayYmd());
  const [userId, setUserId] = useState("");
  const [branchId, setBranchId] = useState("");
  const branches = useBranches(enabled);
  const [staffOptions, setStaffOptions] = useState<StaffOption[]>([]);
  const [report, setReport] = useState<AttendanceReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [downloadNote, setDownloadNote] = useState<string | null>(null);
  const [fix, setFix] = useState<{ key: number; target: FixTarget } | null>(null);
  const [removed, setRemoved] = useState<ShiftRow[]>([]);
  const [restoring, setRestoring] = useState<string | null>(null);
  const [toast, setToast] = useState<AttendanceToastState | null>(null);
  const generation = useRef(0);
  const fixCount = useRef(0);

  const filter = useMemo(() => ({ date, user: userId, branch: branchId }), [date, userId, branchId]);

  const load = useCallback(async () => {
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
      setError(errorText(err, "Could not load attendance"));
    } finally {
      if (gen === generation.current) setLoading(false);
    }
  }, [filter]);

  const loadRemoved = useCallback(async () => {
    try {
      setRemoved(await fetchRemovedShifts(date));
    } catch {
      setRemoved([]); // the list is a side note; the table's own error says what is wrong
    }
  }, [date]);

  useEffect(() => {
    if (!enabled) return;
    void load();
  }, [enabled, load]);

  useEffect(() => {
    if (!enabled) return;
    void loadRemoved();
  }, [enabled, loadRemoved]);

  const closeToast = useCallback(() => setToast(null), []);

  function openFix(target: FixTarget) {
    fixCount.current += 1;
    setFix({ key: fixCount.current, target });
  }

  function fixSaved(message: string) {
    setFix(null);
    setToast({ id: Date.now(), text: message, tone: "ok" });
    void load();
    void loadRemoved();
  }

  async function putBack(row: ShiftRow) {
    setRestoring(row.id);
    try {
      await restoreShift(row.id);
      setToast({ id: Date.now(), text: `Put back ${row.user_username}’s shift.`, tone: "ok" });
      void load();
      void loadRemoved();
    } catch (err) {
      setToast({ id: Date.now(), text: errorText(err, "Could not put the shift back"), tone: "error" });
    } finally {
      setRestoring(null);
    }
  }

  const today = report?.today ?? todayYmd();
  const isToday = date === today;
  // Light polling: only while today is on screen (and the tab is visible — usePolling pauses).
  usePolling(load, { intervalMs: DAY_POLL_MS, enabled: enabled && isToday, immediate: false });

  async function download() {
    setDownloading(true);
    setDownloadError(null);
    setDownloadNote(null);
    try {
      const name = await downloadAttendanceCsv(filter, "daily");
      setDownloadNote(`Downloaded ${name}.`);
    } catch (err) {
      setDownloadError(errorText(err, "Could not download the CSV"));
    } finally {
      setDownloading(false);
    }
  }

  function goTo(next: string) {
    if (!next || next > today) return;
    setDate(next);
    setDownloadNote(null);
    setDownloadError(null);
  }

  // The table shows the report it has (its own date) until the new date arrives.
  const shownDate = report?.from ?? date;
  const stale = !!report && shownDate !== date;
  const { shown, hidden } = report ? dayTableRows(report.staff, shownDate) : { shown: [], hidden: 0 };
  const counts = report ? dayCounts(report.staff, shownDate) : null;
  const nowHHMM = shopNowHHMM();
  const headId = `${idPrefix}-head`;
  const dateLabelId = `${idPrefix}-date-label`;

  return (
    <div className="att-page att-report">
      {!online ? (
        <p className="att-offline" role="status">
          You&rsquo;re offline. This shows what was last loaded; connect to see other days or download.
        </p>
      ) : null}

      <section className="panel" aria-labelledby={headId}>
        <div className="admin-panel-head">
          <h2 id={headId}>Attendance · {periodText(date, date)}</h2>
          <AdminAction
            className="btn btn-primary"
            icon="plus"
            label="Add attendance"
            showLabel
            disabled={!online || !report}
            onClick={() => openFix({ mode: "add", date, userId: userId || undefined })}
          />
          <AdminAction
            className="btn btn-ghost"
            icon="refresh"
            label={loading ? "Loading…" : "Refresh"}
            disabled={!online || loading}
            onClick={() => void load()}
          />
          <p className="muted">
            Every staff member for one day, from fingerprint punches and POS clock in/out. Tap a name
            to see each punch and to change, remove or add a shift.
            {isToday ? " Updates every minute." : ""}
          </p>
        </div>

        <div className="att-report-filters">
          <div className="field att-day-field">
            <span className="field-label" id={dateLabelId}>
              Date
            </span>
            <div className="att-day-nav">
              <button
                type="button"
                className="att-nav-btn"
                aria-label="Previous day"
                onClick={() => goTo(addDaysYmd(date, -1))}
              >
                ‹
              </button>
              <DatePicker value={date} onChange={goTo} labelledBy={dateLabelId} />
              <button
                type="button"
                className="att-nav-btn"
                aria-label="Next day"
                disabled={date >= today}
                onClick={() => goTo(addDaysYmd(date, 1))}
              >
                ›
              </button>
              <button type="button" className="btn btn-ghost att-today-btn" disabled={isToday} onClick={() => goTo(today)}>
                Today
              </button>
            </div>
          </div>
          <StaffFilter id={`${idPrefix}-staff`} value={userId} options={staffOptions} onChange={setUserId} />
          <BranchFilter id={`${idPrefix}-branch`} value={branchId} branches={branches} onChange={setBranchId} />
          <div className="field att-download-field">
            <AdminAction
              className="btn btn-ghost"
              icon="download"
              label={downloading ? "Downloading…" : "Download CSV"}
              showLabel
              disabled={!online || downloading}
              onClick={() => void download()}
            />
          </div>
        </div>
        <DownloadNote error={downloadError} note={downloadNote} />

        {error ? (
          <div className="error" role="alert">
            {error}
          </div>
        ) : null}

        {!report ? (
          error ? (
            <p className="muted" role="status">
              Could not load attendance.
            </p>
          ) : (
            <AdminListSkeleton label="Loading attendance…" />
          )
        ) : shown.length === 0 ? (
          <AdminEmptyState
            icon="team"
            title="Nobody to show for this day"
            description={
              hidden > 0
                ? "The staff you picked had not joined yet on this date."
                : "Add staff on the Staff page. Their fingerprint punches and POS clock in/out show here."
            }
          />
        ) : (
          <>
            {stale ? (
              <p className="muted" role="status">
                Loading {periodText(date, date)}…
              </p>
            ) : null}
            <div className={stale ? "att-stale" : undefined}>
              <AttendanceTable label={`Attendance on ${periodText(shownDate, shownDate)}`} firstColumn="Staff" busy={loading}>
                {shown.map((r) => {
                  const key = `${shownDate}|${r.user_id}`;
                  const shift = shiftText(r.work_start, r.work_end);
                  return (
                    <AttendanceDayRow
                      key={key}
                      rowId={`${idPrefix}-${r.user_id}`}
                      label={r.username}
                      sublabel={[shift, r.is_active ? "" : "inactive"].filter(Boolean).join(" · ") || undefined}
                      day={r.days[shownDate]}
                      today={report.today}
                      nowHHMM={nowHHMM}
                      expanded={!!expanded[key]}
                      onToggle={() => setExpanded((e) => ({ ...e, [key]: !e[key] }))}
                      fixes={{
                        disabled: !online || stale,
                        onAdd: () => openFix({ mode: "add", date: shownDate, userId: r.user_id }),
                        onEdit: (entry) =>
                          openFix({ mode: "edit", date: shownDate, userId: r.user_id, userName: r.username, entry }),
                        onRemove: (entry) =>
                          openFix({ mode: "remove", date: shownDate, userId: r.user_id, userName: r.username, entry }),
                      }}
                    />
                  );
                })}
              </AttendanceTable>
            </div>
            {counts ? (
              <p className="att-day-summary" aria-live="polite">
                {dayCountsText(counts)}
              </p>
            ) : null}
            {hidden > 0 ? (
              <p className="att-hint">
                {hidden} {hidden === 1 ? "person who had" : "people who had"} not joined yet on this date{" "}
                {hidden === 1 ? "is" : "are"} not shown.
              </p>
            ) : null}
          </>
        )}

        {removed.length > 0 ? (
          <details className="att-removed">
            <summary>Removed on this day ({removed.length})</summary>
            <ul aria-label={`Removed shifts on ${periodText(date, date)}`}>
              {removed.map((row) => (
                <li key={row.id}>
                  <span>
                    <strong>{row.user_username}</strong> · {formatTime(row.clocked_in_at)} –{" "}
                    {row.clocked_out_at ? formatTime(row.clocked_out_at) : "still in"}
                    <span className="att-sub">
                      Removed{row.removed_by_username ? ` by ${row.removed_by_username}` : ""}: {row.remove_reason}
                    </span>
                  </span>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    disabled={!online || restoring === row.id}
                    onClick={() => void putBack(row)}
                  >
                    {restoring === row.id ? "Putting back…" : "Put back"}
                  </button>
                </li>
              ))}
            </ul>
          </details>
        ) : null}
      </section>

      {fix ? (
        <ShiftFixDrawer
          key={fix.key}
          open
          target={fix.target}
          staffOptions={staffOptions}
          today={today}
          canWrite={online}
          onClose={() => setFix(null)}
          onSaved={fixSaved}
        />
      ) : null}
      <AttendanceToast toast={toast} onClose={closeToast} />
    </div>
  );
}
