"use client";

import { Fragment, useEffect, useState, type ReactNode } from "react";

import { api } from "@/lib/admin/api";
import { entryLine } from "@/lib/attendanceFix";
import {
  dayChips,
  durationCell,
  formatWorked,
  hhmmTo12h,
  isQuietStatus,
  punchLine,
  runningWorkedSeconds,
  type AttendanceDay,
  type DayEntry,
  type StaffOption,
} from "@/lib/attendanceReport";

/**
 * Shared pieces of the attendance table (Admin → Attendance → Day / Summary and Admin → Staff
 * shifts → Attendance report): the table frame, one expandable day row, status chips, filters.
 */

export type BranchOption = { id: string; code: string; name: string; is_default?: boolean };

/** The shop's branches for the branch filter; [] (picker hidden) when one branch or on failure. */
export function useBranches(enabled: boolean): BranchOption[] {
  const [branches, setBranches] = useState<BranchOption[]>([]);
  useEffect(() => {
    if (!enabled) return;
    let live = true;
    api<BranchOption[]>("/branches/")
      .then((rows) => live && setBranches(rows))
      .catch(() => live && setBranches([]));
    return () => {
      live = false;
    };
  }, [enabled]);
  return branches;
}

export function StatusChips({ day }: { day: Pick<AttendanceDay, "status" | "late_minutes" | "early_minutes" | "missed_out"> }) {
  return (
    <span className="att-badges">
      {dayChips(day).map((c) => (
        <span key={c.label} className="att-badge" data-tone={c.tone}>
          {c.label}
        </span>
      ))}
    </span>
  );
}

/** The frame: a scroll box (the page never scrolls sideways) with the day columns. */
export function AttendanceTable({
  label,
  firstColumn,
  busy,
  children,
  foot,
}: {
  label: string;
  firstColumn: string;
  busy?: boolean;
  children: ReactNode;
  foot?: ReactNode;
}) {
  return (
    <div className="admin-table-region">
      <span className="admin-table-hint" aria-hidden="true">
        Scroll sideways to see all columns
      </span>
      <div className="admin-table-scroll" role="region" aria-label={label} tabIndex={0} aria-busy={busy || undefined}>
        <table className="table att-table">
          <thead>
            <tr>
              <th scope="col">{firstColumn}</th>
              <th scope="col">First in</th>
              <th scope="col">Last out</th>
              <th scope="col" className="num">Working</th>
              <th scope="col" className="num">Break</th>
              <th scope="col" className="num">Total</th>
              <th scope="col">Status</th>
            </tr>
          </thead>
          <tbody>{children}</tbody>
          {foot ? <tfoot>{foot}</tfoot> : null}
        </table>
      </div>
    </div>
  );
}

/** Owner / manager fixes on a day row (staff-shifts.md § Owner / manager). */
export type DayRowFixes = {
  onAdd: () => void;
  onEdit: (entry: DayEntry) => void;
  onRemove: (entry: DayEntry) => void;
  disabled?: boolean;
};

/**
 * One day of one person: the row, and (when expanded) every punch under it. The first cell is
 * the person (day table) or the date (a person's days); it holds the expand button. With
 * `fixes` every row opens (an absent day too) to its shifts with Edit / Remove and Add shift.
 */
export function AttendanceDayRow({
  rowId,
  label,
  sublabel,
  day,
  today,
  nowHHMM,
  expanded,
  onToggle,
  fixes,
}: {
  rowId: string;
  label: string;
  sublabel?: string;
  day: AttendanceDay;
  today: string;
  nowHHMM: string;
  expanded: boolean;
  onToggle: () => void;
  fixes?: DayRowFixes;
}) {
  const detailId = `${rowId}-punches`;
  const hasPunches = day.punches.length > 0;
  const opens = hasPunches || !!fixes;
  const running = runningWorkedSeconds(day, today, nowHHMM);
  const quiet = isQuietStatus(day.status);
  const cols = 7;
  return (
    <Fragment>
      <tr className={quiet ? "is-quiet" : day.status === "absent" ? "is-absent" : undefined} data-status={day.status}>
        <th scope="row">
          {opens ? (
            <button
              type="button"
              className="att-expander"
              aria-expanded={expanded}
              aria-controls={detailId}
              aria-label={`${label}: ${expanded ? "hide" : "show"} ${fixes ? "shifts" : "punches"}`}
              onClick={onToggle}
            >
              <span className="att-chevron" aria-hidden="true">
                ▸
              </span>
              <span className="att-expander-text">{label}</span>
            </button>
          ) : (
            <span className="att-row-label">{label}</span>
          )}
          {sublabel ? <span className="att-sub">{sublabel}</span> : null}
        </th>
        <td>{hhmmTo12h(day.first_in)}</td>
        <td>{hhmmTo12h(day.last_out)}</td>
        <td className="num">
          {running !== null ? (
            <>
              {formatWorked(running)}
              <span className="att-sub">so far</span>
            </>
          ) : (
            durationCell(day.worked_seconds)
          )}
        </td>
        <td className="num">{durationCell(day.break_seconds)}</td>
        <td className="num">{durationCell(day.total_seconds)}</td>
        <td>
          <StatusChips day={day} />
        </td>
      </tr>
      {opens && expanded ? (
        <tr className="att-detail" id={detailId}>
          <td colSpan={cols}>
            {hasPunches ? (
              <ul className="att-punch-line" aria-label={`Punches: ${label}`}>
                {day.punches.map((p, i) => (
                  <li key={`${p.time}-${p.kind}-${i}`} data-kind={p.kind}>
                    {punchLine(p)}
                  </li>
                ))}
              </ul>
            ) : null}
            {fixes ? <DayFixes label={label} entries={day.entries} fixes={fixes} /> : null}
          </td>
        </tr>
      ) : null}
    </Fragment>
  );
}

/** The day's shifts, each with Edit / Remove, and Add shift (owner / manager). */
function DayFixes({ label, entries, fixes }: { label: string; entries: DayEntry[]; fixes: DayRowFixes }) {
  return (
    <div className="att-fixes">
      {entries.length > 0 ? (
        <ul className="att-fix-list" aria-label={`Shifts: ${label}`}>
          {entries.map((e) => (
            <li key={e.id}>
              <span>{entryLine(e)}</span>
              <span className="att-fix-buttons">
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  disabled={fixes.disabled}
                  onClick={() => fixes.onEdit(e)}
                  aria-label={`Change times: ${label} ${entryLine(e)}`}
                >
                  Edit
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm att-danger-text"
                  disabled={fixes.disabled}
                  onClick={() => fixes.onRemove(e)}
                  aria-label={`Remove shift: ${label} ${entryLine(e)}`}
                >
                  Remove
                </button>
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="att-hint">No shifts this day.</p>
      )}
      <button
        type="button"
        className="btn btn-ghost btn-sm"
        disabled={fixes.disabled}
        onClick={fixes.onAdd}
        aria-label={`Add a shift for ${label}`}
      >
        + Add shift
      </button>
    </div>
  );
}

export function StaffFilter({
  id,
  value,
  options,
  onChange,
}: {
  id: string;
  value: string;
  options: StaffOption[];
  onChange: (userId: string) => void;
}) {
  return (
    <div className="field">
      <label htmlFor={id}>Staff</label>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">All staff</option>
        {options.map((s) => (
          <option key={s.id} value={s.id}>
            {s.username}
          </option>
        ))}
      </select>
    </div>
  );
}

export function BranchFilter({
  id,
  value,
  branches,
  onChange,
}: {
  id: string;
  value: string;
  branches: BranchOption[];
  onChange: (branchId: string) => void;
}) {
  if (branches.length <= 1) return null;
  return (
    <div className="field">
      <label htmlFor={id}>Branch</label>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">All branches</option>
        {branches.map((b) => (
          <option key={b.id} value={b.id}>
            {b.name || b.code}
            {b.is_default ? " (default)" : ""}
          </option>
        ))}
      </select>
    </div>
  );
}

/** Download result / error line under the buttons (announced politely). */
export function DownloadNote({ error, note }: { error: string | null; note: string | null }) {
  return (
    <div aria-live="polite">
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : note ? (
        <p className="att-hint">{note}</p>
      ) : null}
    </div>
  );
}
