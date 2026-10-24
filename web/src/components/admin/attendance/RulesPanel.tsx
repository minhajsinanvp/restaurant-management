"use client";

import { FormEvent, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { RULE_LIMITS, rulesError, type AttendanceRules } from "@/lib/attendance";

export type SaveRulesResult = { ok: true } | { ok: false; error: string };

function toNumber(value: string): number {
  return value.trim() === "" ? Number.NaN : Number(value);
}

/** Shop rules for punches: double-tap window and the longest shift before auto-close. */
export function RulesPanel({
  rules,
  error,
  canWrite,
  onSave,
}: {
  rules: AttendanceRules | null;
  error: string | null;
  canWrite: boolean;
  onSave: (rules: AttendanceRules) => Promise<SaveRulesResult>;
}) {
  // Drafts start empty = "show the saved value" so a reload never fights with typing.
  const [tapDraft, setTapDraft] = useState<string | null>(null);
  const [hoursDraft, setHoursDraft] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const tap = tapDraft ?? (rules ? String(rules.double_tap_seconds) : "");
  const hours = hoursDraft ?? (rules ? String(rules.max_shift_hours) : "");
  const next: AttendanceRules = {
    double_tap_seconds: toNumber(tap),
    max_shift_hours: toNumber(hours),
  };
  const dirty =
    !!rules &&
    (next.double_tap_seconds !== rules.double_tap_seconds || next.max_shift_hours !== rules.max_shift_hours);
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
    <section className="panel" aria-labelledby="att-rules-head">
      <div className="admin-panel-head">
        <h2 id="att-rules-head">Rules</h2>
        <p className="muted">How punches turn into shifts for every device in this shop.</p>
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
        <form className="att-rules" onSubmit={onSubmit} noValidate>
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
              A second punch within {tapShown} seconds is ignored. Allowed{" "}
              {RULE_LIMITS.double_tap_seconds.min}–{RULE_LIMITS.double_tap_seconds.max}.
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
              A shift left open longer than {hoursShown} hours is closed with zero time at the next
              punch. Allowed {RULE_LIMITS.max_shift_hours.min}–{RULE_LIMITS.max_shift_hours.max}.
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
      )}
    </section>
  );
}
