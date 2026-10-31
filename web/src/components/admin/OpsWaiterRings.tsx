"use client";

import { useEffect, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { api, ApiError } from "@/lib/admin/api";
import { opsApi } from "@/lib/admin/opsShops";

type Kind = "food" | "table" | "parcel";

type WaiterRingsState = {
  ring_food_on: boolean;
  ring_food_minutes: number;
  ring_table_on: boolean;
  ring_table_minutes: number;
  ring_parcel_on: boolean;
  ring_parcel_minutes: number;
};

/** One ring's draft: the switch and the minutes as typed (checked on Save). */
type RowDraft = { on: boolean; minutes: string };
type Draft = Record<Kind, RowDraft>;

const MINUTES_MIN = 1;
const MINUTES_MAX = 180;

const RINGS: readonly { kind: Kind; label: string; help: string }[] = [
  {
    kind: "food",
    label: "Food served?",
    help: "Table orders: this many minutes after the order goes to the kitchen, the waiter’s phone asks “T5 · Food served?”. A second order to the kitchen starts it again.",
  },
  {
    kind: "table",
    label: "Ask for more or close the bill",
    help: "Table orders: this many minutes after the waiter taps Served, the phone asks the waiter to check the table. Stops when the bill is closed.",
  },
  {
    kind: "parcel",
    label: "Parcel check",
    help: "Takeaway orders: this many minutes after the order goes to the kitchen, the phone asks “Token 12 · Check the parcel” until the waiter taps Given.",
  },
];

function toDraft(s: WaiterRingsState): Draft {
  return {
    food: { on: s.ring_food_on, minutes: String(s.ring_food_minutes) },
    table: { on: s.ring_table_on, minutes: String(s.ring_table_minutes) },
    parcel: { on: s.ring_parcel_on, minutes: String(s.ring_parcel_minutes) },
  };
}

/** Typed minutes as a whole number in range, else null. */
function minutesOf(text: string): number | null {
  if (!/^\d+$/.test(text.trim())) return null;
  const n = Number(text.trim());
  return n >= MINUTES_MIN && n <= MINUTES_MAX ? n : null;
}

/** The fields that differ from what is saved, or null when a minutes box is not valid. */
function changesOf(draft: Draft, saved: WaiterRingsState): Partial<WaiterRingsState> | null {
  const body: Record<string, boolean | number> = {};
  for (const { kind } of RINGS) {
    const row = draft[kind];
    const minutes = minutesOf(row.minutes);
    if (minutes == null) return null;
    const onKey = `ring_${kind}_on` as const;
    const minKey = `ring_${kind}_minutes` as const;
    if (row.on !== saved[onKey]) body[onKey] = row.on;
    if (minutes !== saved[minKey]) body[minKey] = minutes;
  }
  return body as Partial<WaiterRingsState>;
}

/**
 * Superadmin → shop → **Waiter rings** (waiter-rings.md § 1, 2026-10-31): three timed reminders
 * on the phone of the waiter who took the order, each on / off with its own minutes. The shop
 * owner doesn't see it. Loads and saves `/ops/tenants/<id>/waiter-rings/`.
 */
export function OpsWaiterRings({ shopId }: { shopId: string }) {
  const [saved, setSaved] = useState<WaiterRingsState | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const url = `/ops/tenants/${shopId}/waiter-rings/`;

  useEffect(() => {
    let cancelled = false;
    api<WaiterRingsState>(url, opsApi)
      .then((data) => {
        if (cancelled) return;
        setSaved(data);
        setDraft(toDraft(data));
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "Could not load the waiter rings");
      });
    return () => {
      cancelled = true;
    };
  }, [url]);

  const changes = draft && saved ? changesOf(draft, saved) : null;
  const dirty = changes !== null && Object.keys(changes).length > 0;
  const invalid = draft !== null && saved !== null && changes === null;

  function setRow(kind: Kind, row: Partial<RowDraft>) {
    setDraft((d) => (d ? { ...d, [kind]: { ...d[kind], ...row } } : d));
    setNote(null);
  }

  async function save() {
    if (!changes || !dirty) return;
    setSaving(true);
    setError(null);
    setNote(null);
    try {
      const data = await api<WaiterRingsState>(url, { method: "PATCH", ...opsApi, body: changes });
      setSaved(data);
      setDraft(toDraft(data));
      setNote("Saved. Waiters’ phones pick it up within 5 minutes while the app is open.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save the waiter rings");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="panel" aria-labelledby="ops-waiter-rings-head">
      <div className="admin-panel-head">
        <h2 id="ops-waiter-rings-head">Waiter rings</h2>
        <AdminAction
          type="button"
          className="btn btn-primary"
          icon="save"
          label={saving ? "Saving…" : "Save waiter rings"}
          showLabel
          disabled={saving || !dirty}
          onClick={() => void save()}
        />
        <p className="muted">
          The phone of the waiter who took the order vibrates once and shows the reminder; the waiter taps
          the done button or +5 / +10 / +15 min. For now it rings only while the MeelMate app is open. The shop
          owner doesn’t see this.
        </p>
      </div>
      {error ? <div className="error">{error}</div> : null}
      {draft === null ? (
        error ? null : <p className="muted">Loading…</p>
      ) : (
        <fieldset disabled={saving} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
          <ul className="lines">
            {RINGS.map(({ kind, label, help }) => {
              const row = draft[kind];
              const bad = minutesOf(row.minutes) == null;
              const inputId = `ops-ring-${kind}-minutes-${shopId}`;
              return (
                <li key={kind} style={{ flexWrap: "wrap", gap: "0.75rem", alignItems: "flex-start" }}>
                  <label
                    style={{ display: "flex", gap: "0.75rem", alignItems: "flex-start", flex: "1 1 16rem", cursor: "pointer" }}
                  >
                    <input
                      type="checkbox"
                      checked={row.on}
                      onChange={(e) => setRow(kind, { on: e.target.checked })}
                      style={{ marginTop: "0.2rem" }}
                    />
                    <span style={{ display: "flex", flexDirection: "column" }}>
                      <strong>
                        {label} · {row.on ? "On" : "Off"}
                      </strong>
                      <span className="muted" style={{ fontSize: "0.85rem" }}>
                        {help}
                      </span>
                    </span>
                  </label>
                  <div className="field" style={{ flex: "0 0 8rem", margin: 0 }}>
                    <label htmlFor={inputId}>Minutes</label>
                    <input
                      id={inputId}
                      type="number"
                      inputMode="numeric"
                      min={MINUTES_MIN}
                      max={MINUTES_MAX}
                      step={1}
                      value={row.minutes}
                      aria-invalid={bad}
                      onChange={(e) => setRow(kind, { minutes: e.target.value })}
                    />
                  </div>
                </li>
              );
            })}
          </ul>
          {invalid ? (
            <p className="error" role="alert">
              Minutes must be a whole number from {MINUTES_MIN} to {MINUTES_MAX}.
            </p>
          ) : null}
        </fieldset>
      )}
      {note ? (
        <p className="muted" role="status" style={{ marginTop: "0.75rem" }}>
          {note}
        </p>
      ) : null}
    </section>
  );
}
