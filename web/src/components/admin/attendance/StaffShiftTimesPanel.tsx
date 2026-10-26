"use client";

import { FormEvent, useState } from "react";

import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import {
  effectiveShift,
  endsNextDay,
  normalizeHHMM,
  workTimesError,
  type AttendanceStaff,
  type WorkHours,
} from "@/lib/attendance";
import { shiftText } from "@/lib/attendanceReport";

export type SaveHoursResult = { ok: true } | { ok: false; error: string };

type Hours = { work_start: string | null; work_end: string | null };

function without<T>(map: Record<string, T>, id: string): Record<string, T> {
  if (!(id in map)) return map;
  const next = { ...map };
  delete next[id];
  return next;
}

/**
 * Staff with their own shift (biometric.md § Work hours): start / end per person, or "Use shop
 * default". Late / early marks on the attendance table use these.
 */
export function StaffShiftTimesPanel({
  staff,
  error,
  shop,
  canWrite,
  onSave,
}: {
  staff: AttendanceStaff[] | null;
  error: string | null;
  /** The shop's work hours (null while loading). */
  shop: Pick<WorkHours, "work_start" | "work_end"> | null;
  canWrite: boolean;
  onSave: (member: AttendanceStaff, hours: Hours) => Promise<SaveHoursResult>;
}) {
  /** Unsaved [start, end] by staff id; absent = show the saved own times. */
  const [drafts, setDrafts] = useState<Record<string, [string, string]>>({});
  const [rowErrors, setRowErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState<Record<string, boolean>>({});

  const shopShift = shiftText(shop?.work_start, shop?.work_end, true);
  const rows = [...(staff ?? [])]
    .filter((s) => s.is_active)
    .sort((a, b) => a.username.localeCompare(b.username));

  function setDraft(id: string, pair: [string, string]) {
    setDrafts((d) => ({ ...d, [id]: pair }));
    setRowErrors((e) => without(e, id));
  }

  async function save(member: AttendanceStaff, hours: Hours) {
    setSaving((s) => ({ ...s, [member.id]: true }));
    const res = await onSave(member, hours);
    setSaving((s) => ({ ...s, [member.id]: false }));
    if (res.ok) {
      setDrafts((d) => without(d, member.id));
      setRowErrors((e) => without(e, member.id));
    } else {
      setRowErrors((e) => ({ ...e, [member.id]: res.error }));
    }
  }

  function onSubmit(e: FormEvent, member: AttendanceStaff, start: string, end: string) {
    e.preventDefault();
    const problem = workTimesError(start, end);
    if (problem) {
      setRowErrors((r) => ({ ...r, [member.id]: problem }));
      return;
    }
    const a = normalizeHHMM(start);
    const b = normalizeHHMM(end);
    void save(member, { work_start: a || null, work_end: b || null });
  }

  return (
    <section className="panel" aria-labelledby="att-shift-times-head">
      <div className="admin-panel-head">
        <h2 id="att-shift-times-head">Shift times</h2>
        <p className="muted">
          {shopShift
            ? `Everyone works the shop's hours (${shopShift}) unless you give them their own here.`
            : "Set the shop's work hours under Rules, or give staff their own times here, to see late and early marks."}{" "}
          End before start = ends next day.
        </p>
      </div>

      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}

      {!staff ? (
        <p className="muted" role="status">
          {error ? "Could not load the staff list." : "Loading staff…"}
        </p>
      ) : rows.length === 0 ? (
        <AdminEmptyState icon="team" title="No staff yet" description="Add staff on the Staff page first." />
      ) : (
        <ul className="att-staff-list" aria-label="Staff shift times">
          {rows.map((m) => {
            const own = !!(m.work_start && m.work_end);
            const [start, end] = drafts[m.id] ?? [m.work_start ?? "", m.work_end ?? ""];
            const dirty = normalizeHHMM(start) !== (m.work_start ?? "") || normalizeHHMM(end) !== (m.work_end ?? "");
            const busy = Boolean(saving[m.id]);
            const rowError = rowErrors[m.id];
            const eff = effectiveShift(m, shop);
            const startId = `att-own-start-${m.id}`;
            const endId = `att-own-end-${m.id}`;
            const errorId = `att-own-error-${m.id}`;
            return (
              <li key={m.id} className="att-staff-row">
                <div className="att-staff-who">
                  <strong>{m.username}</strong>
                  <span className="muted">
                    {eff
                      ? `${eff.own ? "Own times" : "Shop hours"}: ${shiftText(eff.start, eff.end, true)}`
                      : "No shift times"}
                  </span>
                </div>
                <div className="att-staff-side">
                  <form
                    className="att-shift-form"
                    onSubmit={(e) => onSubmit(e, m, start, end)}
                    noValidate
                    aria-label={`Shift times for ${m.username}`}
                  >
                    <div className="att-shift-inputs">
                      <label htmlFor={startId}>
                        <span className="att-mini-label">Start</span>
                        <input
                          id={startId}
                          type="time"
                          className="att-input att-time"
                          value={start}
                          onChange={(e) => setDraft(m.id, [e.target.value, end])}
                          aria-invalid={rowError ? true : undefined}
                          aria-describedby={rowError ? errorId : undefined}
                        />
                      </label>
                      <label htmlFor={endId}>
                        <span className="att-mini-label">End</span>
                        <input
                          id={endId}
                          type="time"
                          className="att-input att-time"
                          value={end}
                          onChange={(e) => setDraft(m.id, [start, e.target.value])}
                          aria-invalid={rowError ? true : undefined}
                          aria-describedby={rowError ? errorId : undefined}
                        />
                      </label>
                    </div>
                    <div className="att-actions">
                      <button
                        type="submit"
                        className={`btn ${dirty ? "btn-primary" : "btn-ghost"} admin-action admin-action-labeled`}
                        aria-label={`Save shift times for ${m.username}`}
                        disabled={!canWrite || busy || !dirty}
                      >
                        <AdminIcon name="save" />
                        <span>{busy ? "Saving…" : "Save"}</span>
                      </button>
                      {own ? (
                        <button
                          type="button"
                          className="btn btn-ghost att-consent-btn"
                          aria-label={`Use shop default hours for ${m.username}`}
                          disabled={!canWrite || busy}
                          onClick={() => void save(m, { work_start: null, work_end: null })}
                        >
                          Use shop default
                        </button>
                      ) : null}
                    </div>
                  </form>
                  {endsNextDay(start, end) ? <p className="att-hint">Ends next day.</p> : null}
                  {rowError ? (
                    <p id={errorId} className="att-row-error" role="alert">
                      {rowError}
                    </p>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
