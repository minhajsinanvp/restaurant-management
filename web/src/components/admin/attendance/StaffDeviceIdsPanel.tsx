"use client";

import { FormEvent, useMemo, useState } from "react";

import { AdminIcon } from "@/components/admin/AdminIcon";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import {
  deviceIdError,
  hintsForId,
  hintText,
  suggestDeviceId,
  type AttendanceStaff,
  type DeviceUserHint,
} from "@/lib/attendance";

const DATALIST_ID = "att-device-user-ids";

export type SaveDeviceIdResult = { ok: true } | { ok: false; error: string };

/**
 * One row per staff member with their device ID (the user number enrolled on the device).
 * Suggestions come from the users each device reported (`devices/<id>/users/`).
 */
export function StaffDeviceIdsPanel({
  staff,
  error,
  hints,
  canWrite,
  onSave,
}: {
  staff: AttendanceStaff[] | null;
  error: string | null;
  hints: DeviceUserHint[];
  canWrite: boolean;
  onSave: (member: AttendanceStaff, deviceUserId: string) => Promise<SaveDeviceIdResult>;
}) {
  /** Unsaved edits by staff id; absent = show the saved value. */
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [rowErrors, setRowErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState<Record<string, boolean>>({});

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
    setRowErrors((e) => {
      if (!(id in e)) return e;
      const next = { ...e };
      delete next[id];
      return next;
    });
  }

  async function save(e: FormEvent, member: AttendanceStaff) {
    e.preventDefault();
    const value = (drafts[member.id] ?? member.device_user_id).trim();
    const problem = deviceIdError(value);
    if (problem) {
      setRowErrors((r) => ({ ...r, [member.id]: problem }));
      return;
    }
    setSaving((s) => ({ ...s, [member.id]: true }));
    const res = await onSave(member, value);
    setSaving((s) => ({ ...s, [member.id]: false }));
    if (res.ok) {
      setDrafts((d) => {
        const next = { ...d };
        delete next[member.id];
        return next;
      });
    } else {
      setRowErrors((r) => ({ ...r, [member.id]: res.error }));
    }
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
          in the shop. Saving an ID also applies punches that were waiting for it.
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
            return (
              <li key={m.id} className="att-staff-row">
                <div className="att-staff-who">
                  <strong>{m.username}</strong>
                  <span className="muted">
                    {m.role}
                    {m.is_active ? "" : " · inactive (punches are rejected)"}
                  </span>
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
