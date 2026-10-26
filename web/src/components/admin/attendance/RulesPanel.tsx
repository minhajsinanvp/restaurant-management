"use client";

import { FormEvent, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import {
  endsNextDay,
  halfDayHoursText,
  halfDayMinutesFromHours,
  normalizeHHMM,
  RULE_LIMITS,
  rulesError,
  WORK_LIMITS,
  workHoursError,
  type AttendanceRules,
  type AttendanceSettings,
  type WorkHours,
} from "@/lib/attendance";
import { shiftText } from "@/lib/attendanceReport";

export type SaveRulesResult = { ok: true } | { ok: false; error: string };

function toNumber(value: string): number {
  return value.trim() === "" ? Number.NaN : Number(value);
}

/**
 * Shop rules: work hours (late / early / half day on the attendance table) and how punches turn
 * into shifts (double-tap window, longest shift). Two forms, each saved on its own.
 */
export function RulesPanel({
  rules,
  error,
  canWrite,
  onSave,
}: {
  rules: AttendanceSettings | null;
  error: string | null;
  canWrite: boolean;
  onSave: (patch: Partial<AttendanceSettings>, what: "rules" | "hours") => Promise<SaveRulesResult>;
}) {
  return (
    <section className="panel" aria-labelledby="att-rules-head">
      <div className="admin-panel-head">
        <h2 id="att-rules-head">Rules</h2>
        <p className="muted">Work hours for late and half-day marks, and how punches turn into shifts.</p>
      </div>
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}
      {!rules ? (
        <p className="muted" role="status">
          {error ? "Could not load the rules." : "Loading rules…"}
        </p>
      ) : (
        <div className="att-rules-pair">
          <WorkHoursForm rules={rules} canWrite={canWrite} onSave={(patch) => onSave(patch, "hours")} />
          <PunchRulesForm rules={rules} canWrite={canWrite} onSave={(patch) => onSave(patch, "rules")} />
        </div>
      )}
    </section>
  );
}

function WorkHoursForm({
  rules,
  canWrite,
  onSave,
}: {
  rules: AttendanceSettings;
  canWrite: boolean;
  onSave: (patch: WorkHours) => Promise<SaveRulesResult>;
}) {
  // Drafts start null = "show the saved value" so a reload never fights with typing.
  const [startDraft, setStartDraft] = useState<string | null>(null);
  const [endDraft, setEndDraft] = useState<string | null>(null);
  const [graceDraft, setGraceDraft] = useState<string | null>(null);
  const [halfDraft, setHalfDraft] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const start = startDraft ?? rules.work_start ?? "";
  const end = endDraft ?? rules.work_end ?? "";
  const grace = graceDraft ?? String(rules.late_grace_minutes);
  const half = halfDraft ?? halfDayHoursText(rules.half_day_minutes);
  const next: WorkHours = {
    work_start: normalizeHHMM(start) || null,
    work_end: normalizeHHMM(end) || null,
    late_grace_minutes: toNumber(grace),
    half_day_minutes: halfDayMinutesFromHours(half),
  };
  const dirty =
    next.work_start !== rules.work_start ||
    next.work_end !== rules.work_end ||
    next.late_grace_minutes !== rules.late_grace_minutes ||
    next.half_day_minutes !== rules.half_day_minutes;
  const night = endsNextDay(start, end);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const problem = workHoursError(next);
    setFormError(problem);
    if (problem) return;
    setBusy(true);
    const res = await onSave(next);
    setBusy(false);
    if (res.ok) {
      setStartDraft(null);
      setEndDraft(null);
      setGraceDraft(null);
      setHalfDraft(null);
    } else {
      setFormError(res.error);
    }
  }

  return (
    <form className="att-rules" onSubmit={onSubmit} noValidate aria-labelledby="att-hours-head">
      <h3 id="att-hours-head" className="att-subhead">
        Work hours
      </h3>
      <p className="att-hint">
        The usual shift for everyone. Staff with their own times are set under Shift times. Leave
        start and end empty for no late / early marks.
      </p>
      {formError ? (
        <div className="error" role="alert">
          {formError}
        </div>
      ) : null}
      <div className="att-time-pair">
        <div className="field">
          <label htmlFor="att-work-start">Start</label>
          <input
            id="att-work-start"
            type="time"
            value={start}
            onChange={(e) => setStartDraft(e.target.value)}
            aria-describedby="att-work-hint"
          />
        </div>
        <div className="field">
          <label htmlFor="att-work-end">End</label>
          <input
            id="att-work-end"
            type="time"
            value={end}
            onChange={(e) => setEndDraft(e.target.value)}
            aria-describedby="att-work-hint"
          />
        </div>
        {start || end ? (
          <button
            type="button"
            className="btn btn-ghost att-clear-times"
            onClick={() => {
              setStartDraft("");
              setEndDraft("");
            }}
          >
            Clear times
          </button>
        ) : null}
      </div>
      <p id="att-work-hint" className="att-hint">
        End before start = ends next day.
        {night && next.work_start && next.work_end ? ` This shift is ${shiftText(next.work_start, next.work_end, true)}.` : ""}
      </p>
      <div className="field">
        <label htmlFor="att-late-grace">Late after (minutes of grace)</label>
        <input
          id="att-late-grace"
          type="number"
          inputMode="numeric"
          min={WORK_LIMITS.late_grace_minutes.min}
          max={WORK_LIMITS.late_grace_minutes.max}
          step={1}
          value={grace}
          onChange={(e) => setGraceDraft(e.target.value)}
          aria-describedby="att-late-grace-help"
        />
        <p id="att-late-grace-help" className="att-hint">
          Clocking in up to this many minutes after the start is not late. Allowed{" "}
          {WORK_LIMITS.late_grace_minutes.min}–{WORK_LIMITS.late_grace_minutes.max}.
        </p>
      </div>
      <div className="field">
        <label htmlFor="att-half-day">Half day if worked less than (hours)</label>
        <input
          id="att-half-day"
          type="number"
          inputMode="decimal"
          min={WORK_LIMITS.half_day_minutes.min / 60}
          max={WORK_LIMITS.half_day_minutes.max / 60}
          step={0.5}
          value={half}
          placeholder="Off"
          onChange={(e) => setHalfDraft(e.target.value)}
          aria-describedby="att-half-day-help"
        />
        <p id="att-half-day-help" className="att-hint">
          A day with less working time counts as a half day. Leave empty for no half days.
        </p>
      </div>
      <div className="att-actions">
        <AdminAction
          type="submit"
          className="btn btn-primary"
          icon="save"
          label={busy ? "Saving…" : "Save work hours"}
          showLabel
          disabled={!canWrite || busy || !dirty}
        />
      </div>
    </form>
  );
}

function PunchRulesForm({
  rules,
  canWrite,
  onSave,
}: {
  rules: AttendanceRules;
  canWrite: boolean;
  onSave: (patch: AttendanceRules) => Promise<SaveRulesResult>;
}) {
  const [tapDraft, setTapDraft] = useState<string | null>(null);
  const [hoursDraft, setHoursDraft] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const tap = tapDraft ?? String(rules.double_tap_seconds);
  const hours = hoursDraft ?? String(rules.max_shift_hours);
  const next: AttendanceRules = {
    double_tap_seconds: toNumber(tap),
    max_shift_hours: toNumber(hours),
  };
  const dirty = next.double_tap_seconds !== rules.double_tap_seconds || next.max_shift_hours !== rules.max_shift_hours;
  const tapShown = Number.isFinite(next.double_tap_seconds) ? next.double_tap_seconds : "X";
  const hoursShown = Number.isFinite(next.max_shift_hours) ? next.max_shift_hours : "X";

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const problem = rulesError(next);
    setFormError(problem);
    if (problem) return;
    setBusy(true);
    const res = await onSave(next);
    setBusy(false);
    if (res.ok) {
      setTapDraft(null);
      setHoursDraft(null);
    } else {
      setFormError(res.error);
    }
  }

  return (
    <form className="att-rules" onSubmit={onSubmit} noValidate aria-labelledby="att-punch-rules-head">
      <h3 id="att-punch-rules-head" className="att-subhead">
        Punches
      </h3>
      <p className="att-hint">How punches turn into shifts for every device in this shop.</p>
      {formError ? (
        <div className="error" role="alert">
          {formError}
        </div>
      ) : null}
      <div className="field">
        <label htmlFor="att-double-tap">Double-tap window (seconds)</label>
        <input
          id="att-double-tap"
          type="number"
          inputMode="numeric"
          min={RULE_LIMITS.double_tap_seconds.min}
          max={RULE_LIMITS.double_tap_seconds.max}
          step={1}
          value={tap}
          onChange={(e) => setTapDraft(e.target.value)}
          aria-describedby="att-double-tap-help"
        />
        <p id="att-double-tap-help" className="att-hint">
          A second punch within {tapShown} seconds is ignored. Allowed {RULE_LIMITS.double_tap_seconds.min}–
          {RULE_LIMITS.double_tap_seconds.max}.
        </p>
      </div>
      <div className="field">
        <label htmlFor="att-max-shift">Longest shift (hours)</label>
        <input
          id="att-max-shift"
          type="number"
          inputMode="numeric"
          min={RULE_LIMITS.max_shift_hours.min}
          max={RULE_LIMITS.max_shift_hours.max}
          step={1}
          value={hours}
          onChange={(e) => setHoursDraft(e.target.value)}
          aria-describedby="att-max-shift-help"
        />
        <p id="att-max-shift-help" className="att-hint">
          A shift left open longer than {hoursShown} hours is closed with zero time at the next punch.
          Allowed {RULE_LIMITS.max_shift_hours.min}–{RULE_LIMITS.max_shift_hours.max}.
        </p>
      </div>
      <div className="att-actions">
        <AdminAction
          type="submit"
          className="btn btn-primary"
          icon="save"
          label={busy ? "Saving…" : "Save rules"}
          showLabel
          disabled={!canWrite || busy || !dirty}
        />
      </div>
    </form>
  );
}
