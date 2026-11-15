/**
 * Display datetimes in 12-hour clock everywhere in the UI, in the shop's timezone
 * (`tenantLocale.ts`) unless the caller passes `timeZone`.
 */

import { tenantDayEndHour, tenantTimeZone } from "@/lib/tenantLocale";

const TIME_12H: Intl.DateTimeFormatOptions = {
  hour: "numeric",
  minute: "2-digit",
  hour12: true,
};

const DATETIME_12H: Intl.DateTimeFormatOptions = {
  year: "numeric",
  month: "short",
  day: "numeric",
  ...TIME_12H,
};

function with12h(options: Intl.DateTimeFormatOptions): Intl.DateTimeFormatOptions {
  const next: Intl.DateTimeFormatOptions = { ...options, hour12: true };
  // Drop keys set to undefined so they don't keep defaults from a prior merge.
  for (const key of Object.keys(next) as (keyof Intl.DateTimeFormatOptions)[]) {
    if (next[key] === undefined) delete next[key];
  }
  return next;
}

export function formatDateTime(
  iso: string | null | undefined,
  fallback = "—",
  options?: Intl.DateTimeFormatOptions,
): string {
  if (!iso) return fallback;
  try {
    return new Date(iso).toLocaleString(
      undefined,
      with12h({ timeZone: tenantTimeZone(), ...DATETIME_12H, ...options }),
    );
  } catch {
    return iso;
  }
}

export function formatTime(
  iso: string | null | undefined,
  fallback = "—",
  options?: Intl.DateTimeFormatOptions,
): string {
  if (!iso) return fallback;
  try {
    return new Date(iso).toLocaleTimeString(
      undefined,
      with12h({ timeZone: tenantTimeZone(), ...TIME_12H, ...options }),
    );
  } catch {
    return iso;
  }
}

/**
 * A calendar date with no time ("2026-10-13", e.g. a till business date) as
 * "Tue, 13 Oct 2026". Parsed as UTC so the day never shifts with the device timezone.
 */
export function formatBusinessDate(ymd: string | null | undefined, fallback = "—"): string {
  if (!ymd) return fallback;
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(ymd);
  if (!m) return ymd;
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  return d.toLocaleDateString("en-IN", {
    weekday: "short",
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

/**
 * Today's calendar date ("YYYY-MM-DD") in the shop's timezone. Use this for
 * `from`/`to` query params: the API reads them as shop-local dates, so
 * `toISOString().slice(0, 10)` (a UTC date) is a day behind from 00:00 to 05:30 IST.
 */
export function todayYmd(timeZone: string = tenantTimeZone(), now: Date = new Date()): string {
  try {
    // en-CA formats as YYYY-MM-DD.
    return new Intl.DateTimeFormat("en-CA", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(now);
  } catch {
    return now.toISOString().slice(0, 10);
  }
}

/**
 * Today's **business day** ("YYYY-MM-DD", business-day.md): the shop's date with its day ending at
 * `dayEndHour` (default the shop's, 5 am), so at 00:30 it is still last night. Use it wherever the
 * server groups by business day: Reports, Orders, Bills, Expenses, Dashboard.
 */
export function businessTodayYmd(
  timeZone: string = tenantTimeZone(),
  now: Date = new Date(),
  dayEndHour: number = tenantDayEndHour(),
): string {
  return todayYmd(timeZone, new Date(now.getTime() - dayEndHour * 3_600_000));
}

/** The business day as a device-local Date at midnight (for the date pickers' "today"). */
export function businessTodayDate(now: Date = new Date()): Date {
  const [y, m, d] = businessTodayYmd(undefined, now).split("-").map(Number);
  return new Date(y, m - 1, d);
}

/** Calendar-date arithmetic on "YYYY-MM-DD" with no timezone involved. */
export function addDaysYmd(ymd: string, deltaDays: number): string {
  const [y, m, d] = ymd.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  dt.setUTCDate(dt.getUTCDate() + deltaDays);
  return dt.toISOString().slice(0, 10);
}
