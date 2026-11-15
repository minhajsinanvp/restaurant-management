"use client";

import { useState } from "react";

import { ApiError } from "@/lib/admin/api";
import { DAY_END_HOURS, dayEndLabel } from "@/lib/businessDay";
import { rememberTenantLocale, tenantCurrency, tenantTimeZone } from "@/lib/tenantLocale";

export type BusinessDaySettings = { day_end_hour?: number };

/**
 * Admin → Shop profile → **Business day** (business-day.md, 2026-11-15): when the shop's day ends
 * (12 am .. 8 am, default 5 am). A bill made after midnight but before that hour counts for the
 * night before in Reports, Orders, Expenses and Day close; the bill keeps its real date and time.
 * Saves on change (only `day_end_hour` is sent).
 */
export function BusinessDayPanel({
  settings,
  canEdit,
  save,
  onSaved,
}: {
  settings: BusinessDaySettings;
  canEdit: boolean;
  save: (body: BusinessDaySettings) => Promise<BusinessDaySettings>;
  onSaved: (saved: BusinessDaySettings) => void;
}) {
  const hour = typeof settings.day_end_hour === "number" ? settings.day_end_hour : 5;
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function change(next: number) {
    if (busy || !canEdit || next === hour) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const data = await save({ day_end_hour: next });
      const saved = typeof data.day_end_hour === "number" ? data.day_end_hour : next;
      onSaved({ day_end_hour: saved });
      // This device's "today" follows at once (Reports / Orders date pickers).
      rememberTenantLocale({ timezone: tenantTimeZone(), currency_code: tenantCurrency(), day_end_hour: saved });
      setNote(`Saved. A day now runs until ${dayEndLabel(saved).replace(" (default)", "")} the next morning.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save — check your connection");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel" aria-labelledby="sp-bday-title">
      <h2 id="sp-bday-title">Business day</h2>
      <div className="field">
        <label htmlFor="sp-day_end_hour">Day ends at</label>
        <select
          id="sp-day_end_hour"
          value={hour}
          disabled={!canEdit || busy}
          onChange={(e) => void change(Number(e.target.value))}
          aria-describedby="sp-bday-hint"
          style={{ maxWidth: "16rem" }}
        >
          {DAY_END_HOURS.map((h) => (
            <option key={h} value={h}>
              {dayEndLabel(h)}
            </option>
          ))}
        </select>
        <p className="sp-hint" id="sp-bday-hint">
          Open past midnight? A bill made after 12 am but before this time counts for the night before in Reports,
          Orders, Expenses and Day close. The bill itself keeps its real date and time.
        </p>
      </div>
      {error ? <div className="error">{error}</div> : null}
      {note ? (
        <p className="muted" role="status">
          {note}
        </p>
      ) : null}
    </section>
  );
}
