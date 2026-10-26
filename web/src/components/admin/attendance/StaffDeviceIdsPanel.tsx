"use client";

import { FormEvent, useMemo, useState } from "react";

import { AdminIcon } from "@/components/admin/AdminIcon";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import {
  consentDateText,
  consentSentence,
  consentState,
  consentTickNeeded,
  deviceIdError,
  hintsForId,
  hintText,
  staffDeviceIdBody,
  suggestDeviceId,
  withdrawOffered,
  type AttendanceStaff,
  type DeviceUserHint,
  type StaffDeviceIdBody,
} from "@/lib/attendance";

const DATALIST_ID = "att-device-user-ids";

export type SaveDeviceIdResult =
  | { ok: true }
  | { ok: false; error: string; /** Server said `consent_required`. */ consentRequired?: boolean };

function without<T>(map: Record<string, T>, id: string): Record<string, T> {
  if (!(id in map)) return map;
  const next = { ...map };
  delete next[id];
  return next;
}

/**
 * One row per staff member with their device ID (the user number enrolled on the device).
 * Suggestions come from the users each device reported (`devices/<id>/users/`).
 *
 * Consent (DPDP, biometric.md § Staff consent): a new ID for someone without consent needs
 * the "agreed" tick; staff linked before consent existed show "Consent not recorded" with a
 * one-tap Record consent; clearing an ID offers "Also withdraw consent".
 */
export function StaffDeviceIdsPanel({
  staff,
  error,
  hints,
  canWrite,
  onSave,
  onRecordConsent,
}: {
  staff: AttendanceStaff[] | null;
  error: string | null;
  hints: DeviceUserHint[];
  canWrite: boolean;
  onSave: (member: AttendanceStaff, body: StaffDeviceIdBody) => Promise<SaveDeviceIdResult>;
  /** Confirm and record consent for someone who already has an ID. */
  onRecordConsent: (member: AttendanceStaff) => Promise<SaveDeviceIdResult | null>;
}) {
  /** Unsaved edits by staff id; absent = show the saved value. */
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [rowErrors, setRowErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState<Record<string, boolean>>({});
  /** "agreed to use their fingerprint" ticks, by staff id. */
  const [consentTicks, setConsentTicks] = useState<Record<string, boolean>>({});
  /** "Also withdraw consent" ticks, by staff id. */
  const [withdrawTicks, setWithdrawTicks] = useState<Record<string, boolean>>({});
  /** The server asked for consent although our copy said it was there (changed elsewhere). */
  const [forceConsent, setForceConsent] = useState<Record<string, boolean>>({});

  const takenIds = useMemo(
    () => (staff ?? []).map((s) => s.device_user_id).filter(Boolean),
    [staff],
  );
  const datalist = useMemo(() => {
    const seen = new Set<string>();
    return hints.filter((h) => {
      const key = `${h.deviceUserId}|${h.deviceName}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }, [hints]);

  function setDraft(id: string, value: string) {
    setDrafts((d) => ({ ...d, [id]: value }));
    setRowErrors((e) => without(e, id));
  }

  function clearRow(id: string) {
    setDrafts((d) => without(d, id));
    setConsentTicks((t) => without(t, id));
    setWithdrawTicks((t) => without(t, id));
    setForceConsent((f) => without(f, id));
  }

  async function save(e: FormEvent, member: AttendanceStaff) {
    e.preventDefault();
    const value = (drafts[member.id] ?? member.device_user_id).trim();
    const problem = deviceIdError(value);
    if (problem) {
      setRowErrors((r) => ({ ...r, [member.id]: problem }));
      return;
    }
    const forced = Boolean(forceConsent[member.id]) && value !== "";
    const needsTick = consentTickNeeded(member, value) || forced;
    if (needsTick && !consentTicks[member.id]) {
      setRowErrors((r) => ({
        ...r,
        [member.id]: `Tick the box to confirm ${member.username} agreed to use their fingerprint.`,
      }));
      document.getElementById(`att-consent-${member.id}`)?.focus();
      return;
    }
    const body = forced
      ? { device_user_id: value, consent: true }
      : staffDeviceIdBody(member, value, {
          consent: consentTicks[member.id],
          withdraw: withdrawTicks[member.id],
        });
    setSaving((s) => ({ ...s, [member.id]: true }));
    const res = await onSave(member, body);
    setSaving((s) => ({ ...s, [member.id]: false }));
    if (res.ok) {
      clearRow(member.id);
    } else {
      if (res.consentRequired) setForceConsent((f) => ({ ...f, [member.id]: true }));
      setRowErrors((r) => ({ ...r, [member.id]: res.error }));
    }
  }

  async function recordConsent(member: AttendanceStaff) {
    setSaving((s) => ({ ...s, [member.id]: true }));
    const res = await onRecordConsent(member);
    setSaving((s) => ({ ...s, [member.id]: false }));
    if (!res) return;
    if (res.ok) setRowErrors((r) => without(r, member.id));
    else setRowErrors((r) => ({ ...r, [member.id]: res.error }));
  }

  const rows = staff ?? [];
  const sorted = [...rows].sort(
    (a, b) => Number(b.is_active) - Number(a.is_active) || a.username.localeCompare(b.username),
  );

  return (
    <section className="panel" aria-labelledby="att-staff-head">
      <div className="admin-panel-head">
        <h2 id="att-staff-head">Staff device IDs</h2>
        <p className="muted">
          The device ID is the user number enrolled on the device. Use the same ID on every device
          in the shop. Saving an ID also applies punches that were waiting for it. Before giving
          someone an ID, ask them: their fingerprint stays on the device and MeelMate never gets
          it.
        </p>
      </div>

      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}

      <datalist id={DATALIST_ID}>
        {datalist.map((h) => (
          <option key={`${h.deviceUserId}|${h.deviceName}`} value={h.deviceUserId}>
            {hintText(h)}
          </option>
        ))}
      </datalist>

      {!staff ? (
        <p className="muted" role="status">
          {error ? "Could not load the staff list." : "Loading staff…"}
        </p>
      ) : rows.length === 0 ? (
        <AdminEmptyState
          icon="team"
          title="No staff yet"
          description="Add staff on the Staff page, then give each one a device ID here."
        />
      ) : (
        <ul className="att-staff-list" aria-label="Staff device IDs">
          {sorted.map((m) => {
            const saved = m.device_user_id;
            const value = drafts[m.id] ?? saved;
            const dirty = value.trim() !== saved;
            const busy = Boolean(saving[m.id]);
            const rowError = rowErrors[m.id];
            const onDevice = hintsForId(hints, value);
            const usedBy =
              dirty && value.trim()
                ? rows.find((o) => o.id !== m.id && o.device_user_id === value.trim())
                : undefined;
            const suggestion =
              !value.trim() && m.is_active ? suggestDeviceId(m.username, hints, takenIds) : null;
            const suggestionHint = suggestion ? hintsForId(hints, suggestion)[0] : null;
            const inputId = `att-staff-${m.id}`;
            const errorId = `${inputId}-error`;
            const hintId = `${inputId}-hint`;
            const consentId = `att-consent-${m.id}`;
            const withdrawId = `att-withdraw-${m.id}`;
            const consent = consentState(m);
            const askConsent =
              dirty && (consentTickNeeded(m, value) || (Boolean(forceConsent[m.id]) && value.trim() !== ""));
            const offerWithdraw = dirty && withdrawOffered(m, value);
            return (
              <li key={m.id} className="att-staff-row">
                <div className="att-staff-who">
                  <strong>{m.username}</strong>
                  <span className="muted">
                    {m.role}
                    {m.is_active ? "" : " · inactive (punches are rejected)"}
                  </span>
                  {consent === "given" ? (
                    <span className="att-consent-line">
                      <span className="att-badge" data-tone="ok">
                        Consent given {consentDateText(m.consent_at)}
                      </span>
                    </span>
                  ) : consent === "missing" ? (
                    <span className="att-consent-line">
                      <span className="att-badge" data-tone="warn">
                        Consent not recorded
                      </span>
                      <button
                        type="button"
                        className="btn btn-ghost att-consent-btn"
                        disabled={!canWrite || busy}
                        onClick={() => void recordConsent(m)}
                        aria-label={`Record consent for ${m.username}`}
                      >
                        Record consent
                      </button>
                    </span>
                  ) : null}
                </div>
                <div className="att-staff-side">
                  <form className="att-staff-form" onSubmit={(e) => void save(e, m)} noValidate>
                    <label className="att-sr" htmlFor={inputId}>
                      Device ID for {m.username}
                    </label>
                    <input
                      id={inputId}
                      className="att-input"
                      value={value}
                      onChange={(e) => setDraft(m.id, e.target.value)}
                      list={DATALIST_ID}
                      placeholder="Device ID"
                      autoComplete="off"
                      spellCheck={false}
                      maxLength={32}
                      aria-invalid={rowError ? true : undefined}
                      aria-describedby={`${hintId} ${errorId}`}
                    />
                    <button
                      type="submit"
                      className={`btn ${dirty ? "btn-primary" : "btn-ghost"} admin-action admin-action-labeled`}
                      aria-label={`${value.trim() || !saved ? "Save" : "Clear"} device ID for ${m.username}`}
                      disabled={!canWrite || busy || !dirty}
                    >
                      <AdminIcon name="save" />
                      <span>{busy ? "Saving…" : value.trim() || !saved ? "Save" : "Clear"}</span>
                    </button>
                  </form>
                  {askConsent ? (
                    <label className="att-check" htmlFor={consentId}>
                      <input
                        id={consentId}
                        type="checkbox"
                        checked={Boolean(consentTicks[m.id])}
                        required
                        aria-required="true"
                        onChange={(e) => {
                          const on = e.target.checked;
                          setConsentTicks((t) => ({ ...t, [m.id]: on }));
                          if (on) setRowErrors((r) => without(r, m.id));
                        }}
                      />
                      <span>{consentSentence(m.username)}</span>
                    </label>
                  ) : null}
                  {offerWithdraw ? (
                    <label className="att-check" htmlFor={withdrawId}>
                      <input
                        id={withdrawId}
                        type="checkbox"
                        checked={Boolean(withdrawTicks[m.id])}
                        onChange={(e) => {
                          const on = e.target.checked;
                          setWithdrawTicks((t) => ({ ...t, [m.id]: on }));
                        }}
                      />
                      <span>Also withdraw consent</span>
                    </label>
                  ) : null}
                  {usedBy && !rowError ? (
                    <p className="att-row-error">
                      Already used by {usedBy.username}. Clear it there first.
                    </p>
                  ) : null}
                  {onDevice.length > 0 ? (
                    <p id={hintId} className="att-hint">
                      On device: {onDevice.map((h) => `${h.name || "no name"} (${h.deviceName})`).join(", ")}
                    </p>
                  ) : suggestion && suggestionHint ? (
                    <button
                      type="button"
                      className="att-suggest"
                      onClick={() => setDraft(m.id, suggestion)}
                    >
                      Use {hintText(suggestionHint)}
                    </button>
                  ) : value.trim() && hints.length > 0 ? (
                    <p id={hintId} className="att-hint">
                      No one with ID {value.trim()} on the devices yet.
                    </p>
                  ) : null}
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
