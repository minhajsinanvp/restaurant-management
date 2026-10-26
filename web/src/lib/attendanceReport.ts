/**
 * Attendance report (Admin → Staff shifts → Attendance report).
 * Contract: docs/v2/types/staff-shifts.md § Attendance report —
 * `GET /api/v1/shifts/report/?from&to[&user][&branch][&export=daily|summary]`, owner / manager.
 *
 * API calls and types, plus the pure helpers the page uses (hours text, range limits, day
 * grid, chips) so they can be unit tested without a DOM.
 */

import { api, apiDownload, ApiError } from "@/lib/admin/api";
import { saveBlob } from "@/lib/download";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type ShiftSourceKind = "manual" | "biometric";

export type AttendanceDay = {
  /** Shop-local "HH:MM". */
  first_in: string;
  /** Shop-local "HH:MM"; null while a shift of that day is still open. */
  last_out: string | null;
  worked_seconds: number;
  shifts: number;
  open: boolean;
  missed_out: boolean;
  sources: ShiftSourceKind[];
};

export type AttendanceReportRow = {
  user_id: string;
  username: string;
  role: string;
  is_active: boolean;
  device_user_id: string;
  days_present: number;
  worked_seconds: number;
  open_shifts: number;
  missed_punches: number;
  /** Only dates with at least one shift. */
  days: Record<string, AttendanceDay>;
};

export type AttendanceReport = {
  from: string;
  to: string;
  timezone: string;
  /** Every date from..to. */
  days: string[];
  staff: AttendanceReportRow[];
  totals: { staff_count: number; days_present: number; worked_seconds: number };
};

export type ReportFilter = {
  from: string;
  to: string;
  /** Staff user id; "" / undefined = everyone. */
  user?: string;
  /** Branch id; "" / undefined = all branches. */
  branch?: string;
};

export type ReportExport = "daily" | "summary";

/** The API refuses longer ranges (`validation_error`). */
export const REPORT_MAX_DAYS = 31;

// ---------------------------------------------------------------------------
// API
// ---------------------------------------------------------------------------

/** Query string for the report (and its CSV exports). */
export function reportQuery(f: ReportFilter, exportKind?: ReportExport): string {
  const q = new URLSearchParams();
  q.set("from", f.from);
  q.set("to", f.to);
  if (f.user) q.set("user", f.user);
  if (f.branch) q.set("branch", f.branch);
  if (exportKind) q.set("export", exportKind);
  return q.toString();
}

export function fetchAttendanceReport(f: ReportFilter): Promise<AttendanceReport> {
  return api<AttendanceReport>(`/shifts/report/?${reportQuery(f)}`);
}

/** "attendance-2026-10-01-to-2026-10-27[-summary].csv" — the server's name, when it sends none. */
export function fallbackCsvName(f: Pick<ReportFilter, "from" | "to">, kind: ReportExport): string {
  return `attendance-${f.from}-to-${f.to}${kind === "summary" ? "-summary" : ""}.csv`;
}

/** Fetch the CSV with the admin sign-in and save it under the server's filename. */
export async function downloadAttendanceCsv(f: ReportFilter, kind: ReportExport): Promise<string> {
  const file = await apiDownload(`/shifts/report/?${reportQuery(f, kind)}`);
  const name = file.filename || fallbackCsvName(f, kind);
  saveBlob(file.blob, name);
  return name;
}

/** 403: only the owner / a manager sees the report. */
export function isReportForbidden(err: unknown): boolean {
  return err instanceof ApiError && err.status === 403;
}

// ---------------------------------------------------------------------------
// Pure helpers
// ---------------------------------------------------------------------------

/** "7h 30m", "45m", "0m" — same style as the Today tab. Rounded to the nearest minute. */
export function formatWorked(seconds: number | null | undefined): string {
  const sec = typeof seconds === "number" && Number.isFinite(seconds) && seconds > 0 ? seconds : 0;
  const minutes = Math.round(sec / 60);
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
}

/** Shop-local "HH:MM" → "9:05 AM" (12-hour, like every other time in the app). */
export function hhmmTo12h(hhmm: string | null | undefined, fallback = "—"): string {
  if (!hhmm) return fallback;
  const m = /^(\d{1,2}):(\d{2})/.exec(hhmm.trim());
  if (!m) return hhmm;
  const h = Number(m[1]);
  const min = m[2];
  if (h > 23 || Number(min) > 59) return hhmm;
  const suffix = h < 12 ? "AM" : "PM";
  const h12 = h % 12 === 0 ? 12 : h % 12;
  return `${h12}:${min} ${suffix}`;
}

function ymdToUtc(ymd: string): number | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(ymd);
  if (!m) return null;
  const t = Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  const d = new Date(t);
  // Reject 2026-02-31 and friends.
  if (d.getUTCFullYear() !== Number(m[1]) || d.getUTCMonth() !== Number(m[2]) - 1 || d.getUTCDate() !== Number(m[3])) {
    return null;
  }
  return t;
}

/** Days in from..to counting both ends (1 for a single day); null for bad dates. */
export function inclusiveDays(from: string, to: string): number | null {
  const a = ymdToUtc(from);
  const b = ymdToUtc(to);
  if (a === null || b === null) return null;
  return Math.round((b - a) / 86_400_000) + 1;
}

/** Why this range can't be shown (null = fine). Max {@link REPORT_MAX_DAYS} days. */
export function rangeProblem(range: { from: string; to: string }): string | null {
  if (!range.from || !range.to) return "Pick a start and an end date.";
  const days = inclusiveDays(range.from, range.to);
  if (days === null) return "Pick a start and an end date.";
  if (days < 1) return "The end date is before the start date.";
  if (days > REPORT_MAX_DAYS) {
    return `That is ${days} days. The report shows up to ${REPORT_MAX_DAYS} days at a time — pick one month or less (for a longer period, download one month at a time).`;
  }
  return null;
}

/** 1st of this month → today (shop dates). `today` is "YYYY-MM-DD". */
export function defaultReportRange(today: string): { from: string; to: string } {
  return { from: `${today.slice(0, 8)}01`, to: today };
}

export type DayChip = { label: string; tone: "ok" | "warn" | "bad" | "muted" };

/** Notes for one day: "Still clocked in", "Missed clock-out", "Fingerprint", "POS", "2 shifts". */
export function dayChips(day: AttendanceDay): DayChip[] {
  const chips: DayChip[] = [];
  if (day.open) chips.push({ label: "Still clocked in", tone: "warn" });
  if (day.missed_out) chips.push({ label: "Missed clock-out", tone: "bad" });
  if (day.sources.includes("biometric")) chips.push({ label: "Fingerprint", tone: "muted" });
  if (day.sources.includes("manual")) chips.push({ label: "POS", tone: "muted" });
  if (day.shifts > 1) chips.push({ label: `${day.shifts} shifts`, tone: "muted" });
  return chips;
}

export type DayGridRow = { date: string; day: AttendanceDay | null };

/** Every date of the report for one person; `day` null = absent that day. */
export function dayGrid(report: Pick<AttendanceReport, "days" | "from" | "to">, row: Pick<AttendanceReportRow, "days">): DayGridRow[] {
  const dates = report.days.length > 0 ? report.days : datesBetween(report.from, report.to);
  return dates.map((date) => ({ date, day: row.days[date] ?? null }));
}

/** "YYYY-MM-DD" list from..to (inclusive); [] for bad or reversed dates. Capped at 366. */
export function datesBetween(from: string, to: string): string[] {
  const a = ymdToUtc(from);
  const b = ymdToUtc(to);
  if (a === null || b === null || b < a) return [];
  const out: string[] = [];
  for (let t = a; t <= b && out.length < 366; t += 86_400_000) {
    out.push(new Date(t).toISOString().slice(0, 10));
  }
  return out;
}

export type ReportTotals = {
  staffCount: number;
  daysPresent: number;
  workedSeconds: number;
  openShifts: number;
  missedPunches: number;
};

/** Totals row: the server's totals, plus open / missed added up from the rows. */
export function reportTotals(report: Pick<AttendanceReport, "staff" | "totals">): ReportTotals {
  let open = 0;
  let missed = 0;
  for (const r of report.staff) {
    open += r.open_shifts || 0;
    missed += r.missed_punches || 0;
  }
  return {
    staffCount: report.totals.staff_count,
    daysPresent: report.totals.days_present,
    workedSeconds: report.totals.worked_seconds,
    openShifts: open,
    missedPunches: missed,
  };
}

export type StaffOption = { id: string; username: string };

/** Staff picker options, merged from report rows seen so far, sorted by name. */
export function mergeStaffOptions(prev: StaffOption[], rows: Pick<AttendanceReportRow, "user_id" | "username">[]): StaffOption[] {
  const byId = new Map(prev.map((o) => [o.id, o]));
  for (const r of rows) byId.set(r.user_id, { id: r.user_id, username: r.username });
  return [...byId.values()].sort((a, b) => a.username.localeCompare(b.username));
}

/** "1 Oct – 27 Oct 2026" style period text from two shop dates (no time zone maths). */
export function periodText(from: string, to: string): string {
  const fmt = (ymd: string, withYear: boolean) => {
    const t = ymdToUtc(ymd);
    if (t === null) return ymd;
    return new Date(t).toLocaleDateString("en-IN", {
      day: "numeric",
      month: "short",
      ...(withYear ? { year: "numeric" } : {}),
      timeZone: "UTC",
    });
  };
  if (from === to) return fmt(from, true);
  const sameYear = from.slice(0, 4) === to.slice(0, 4);
  return `${fmt(from, !sameYear)} – ${fmt(to, true)}`;
}
