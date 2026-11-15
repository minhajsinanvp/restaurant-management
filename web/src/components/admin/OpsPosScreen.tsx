"use client";

import { useEffect, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { api, ApiError } from "@/lib/admin/api";
import { opsApi } from "@/lib/admin/opsShops";
import { DAY_END_HOURS, dayEndLabel } from "@/lib/businessDay";

type PosScreenState = { pos_top_sellers: boolean; staff_app_attendance: boolean; day_end_hour: number };
type SwitchKey = "pos_top_sellers" | "staff_app_attendance";


type Choice = { value: boolean; label: string; help: string };

const SWITCHES: { key: SwitchKey; legend: string; choices: readonly Choice[]; on: string; off: string }[] = [
  {
    key: "pos_top_sellers",
    legend: "Top sellers on POS",
    choices: [
      {
        value: true,
        label: "Show Top sellers",
        help: "A ★ Top sellers button with the 24 most-sold items of the last 30 days. Counter and the table / token ticket open on it once at least 4 items have sold.",
      },
      {
        value: false,
        label: "Hide Top sellers",
        help: "No ★ Top sellers button. Counter and the ticket always open on All, the full menu.",
      },
    ],
    on: "The ★ Top sellers button comes back when the shop next opens the POS.",
    off: "The ★ Top sellers button goes away when the shop next opens the POS.",
  },
  {
    key: "staff_app_attendance",
    legend: "Attendance in the staff phone app",
    choices: [
      {
        value: true,
        label: "Show attendance",
        help: "Account → Attendance in the phone app: today’s check in, last check out, hours and break, the last 7 days, and requests to add a missed shift or remove a wrong one (the owner approves in Admin). Needs Shifts or the attendance machine.",
      },
      {
        value: false,
        label: "Hide attendance",
        help: "Staff don’t see attendance in the phone app and can’t send requests. Admin → Attendance works as before.",
      },
    ],
    on: "Staff see Attendance in the phone app’s Account screen after their next refresh.",
    off: "Attendance leaves the phone app’s Account screen after the next refresh.",
  },
];

/**
 * Superadmin → shop → **POS screen**: the ★ Top sellers chip on or off for the whole shop
 * (quick-bill.md § Short codes and top sellers, 2026-10-30) and attendance in the staff phone app
 * (staff-shifts.md § Shop switch, 2026-10-31). The shop owner doesn't see it. Loads and saves both
 * on `/ops/tenants/<id>/pos-screen/`.
 */
export function OpsPosScreen({ shopId }: { shopId: string }) {
  const [saved, setSaved] = useState<PosScreenState | null>(null);
  const [draft, setDraft] = useState<PosScreenState | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const url = `/ops/tenants/${shopId}/pos-screen/`;

  useEffect(() => {
    let cancelled = false;
    api<PosScreenState>(url, opsApi)
      .then((data) => {
        if (cancelled) return;
        // An older server sends only pos_top_sellers: attendance reads as off.
        const state = {
          pos_top_sellers: data.pos_top_sellers,
          staff_app_attendance: !!data.staff_app_attendance,
          // An older server has no business day setting: it used 5 am.
          day_end_hour: typeof data.day_end_hour === "number" ? data.day_end_hour : 5,
        };
        setSaved(state);
        setDraft(state);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "Could not load the POS screen settings");
      });
    return () => {
      cancelled = true;
    };
  }, [url]);

  const changed = draft && saved ? SWITCHES.filter((s) => draft[s.key] !== saved[s.key]) : [];
  const hourChanged = !!draft && !!saved && draft.day_end_hour !== saved.day_end_hour;

  async function save() {
    if (!draft || (changed.length === 0 && !hourChanged)) return;
    setSaving(true);
    setError(null);
    setNote(null);
    try {
      const body: Record<string, boolean | number> = Object.fromEntries(changed.map((s) => [s.key, draft[s.key]]));
      if (hourChanged) body.day_end_hour = draft.day_end_hour;
      const data = await api<PosScreenState>(url, { method: "PATCH", ...opsApi, body });
      setSaved(data);
      setDraft(data);
      const notes = changed.map((s) => (data[s.key] ? s.on : s.off));
      if (hourChanged) {
        notes.push(`Reports, Orders and Expenses now count a day until ${dayEndLabel(data.day_end_hour).replace(" (default)", "")}.`);
      }
      setNote(`Saved. ${notes.join(" ")}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save the POS screen settings");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="panel" aria-labelledby="ops-pos-screen-head">
      <div className="admin-panel-head">
        <h2 id="ops-pos-screen-head">POS screen</h2>
        <AdminAction
          type="button"
          className="btn btn-primary"
          icon="save"
          label={saving ? "Saving…" : "Save POS screen"}
          showLabel
          disabled={saving || (changed.length === 0 && !hourChanged)}
          onClick={() => void save()}
        />
        <p className="muted">What the shop’s billing screen and staff phone app show, and when its business day ends.</p>
      </div>
      {error ? <div className="error">{error}</div> : null}
      {draft === null ? (
        error ? null : <p className="muted">Loading…</p>
      ) : (
        SWITCHES.map((sw, i) => (
          <fieldset
            key={sw.key}
            disabled={saving}
            style={{ border: 0, padding: 0, margin: i ? "1.25rem 0 0" : 0, minWidth: 0 }}
          >
            <legend className="muted" style={{ padding: 0, marginBottom: "0.5rem" }}>
              {sw.legend}
            </legend>
            <ul className="lines">
              {sw.choices.map((c) => (
                <li key={String(c.value)}>
                  <label
                    style={{ display: "flex", gap: "0.75rem", alignItems: "flex-start", flex: "1 1 auto", cursor: "pointer" }}
                  >
                    <input
                      type="radio"
                      name={`ops-${sw.key}-${shopId}`}
                      checked={draft[sw.key] === c.value}
                      onChange={() => setDraft({ ...draft, [sw.key]: c.value })}
                      style={{ marginTop: "0.2rem" }}
                    />
                    <span style={{ display: "flex", flexDirection: "column" }}>
                      <strong>{c.label}</strong>
                      <span className="muted" style={{ fontSize: "0.85rem" }}>
                        {c.help}
                      </span>
                    </span>
                  </label>
                </li>
              ))}
            </ul>
          </fieldset>
        ))
      )}
      {draft !== null ? (
        <div style={{ marginTop: "1.25rem", display: "flex", flexDirection: "column", gap: "0.35rem" }}>
          <label className="muted" htmlFor={`ops-day-end-${shopId}`}>
            Business day ends at
          </label>
          <select
            id={`ops-day-end-${shopId}`}
            value={draft.day_end_hour}
            disabled={saving}
            onChange={(e) => setDraft({ ...draft, day_end_hour: Number(e.target.value) })}
            style={{ maxWidth: "16rem" }}
          >
            {DAY_END_HOURS.map((h) => (
              <option key={h} value={h}>
                {dayEndLabel(h)}
              </option>
            ))}
          </select>
          <span className="muted" style={{ fontSize: "0.85rem" }}>
            A bill made after midnight but before this hour counts for the night before in Reports, Orders, Expenses
            and Day close. The bill itself keeps its real date and time. The shop can also change it in Shop profile.
          </span>
        </div>
      ) : null}
      {note ? (
        <p className="muted" role="status" style={{ marginTop: "0.75rem" }}>
          {note}
        </p>
      ) : null}
    </section>
  );
}
