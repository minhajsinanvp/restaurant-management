/**
 * Attendance table (Admin → Attendance → Day / Summary, Admin → Staff shifts → Attendance report).
 * Contract: docs/v2/types/staff-shifts.md § Attendance report + § Attendance day view (report v2) —
 * `GET /api/v1/shifts/report/?from&to | ?date [&user][&branch][&export=daily|summary]`,
 * owner / manager.
 *
 * API calls and types, plus the pure helpers the views use (status words and colours, hours text,
 * punch lines, day counts, range limits) so they can be unit tested without a DOM.
 */

import { api, apiDownload, ApiError } from "@/lib/admin/api";
import { todayYmd } from "@/lib/datetime";
import { saveBlob } from "@/lib/download";
import { tenantTimeZone } from "@/lib/tenantLocale";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

/** manual = POS clock in; admin = added in Admin; request = a staff request approved here. */
export type ShiftSourceKind = "manual" | "biometric" | "admin" | "request";

export type AttendanceStatus =
  | "present"
  | "half_day"
  | "still_in"
  | "absent"
  | "not_in"
  | "upcoming"
  | "not_joined";

export type DayPunch = {
  /** Shop-local "HH:MM". */
  time: string;
  kind: "in" | "out";
  source: ShiftSourceKind;
  /** An out after midnight of that date (night shift). */
  next_day: boolean;
};

/** One shift of the day, for Edit / Remove (staff-shifts.md § Report additions). */
export type DayEntry = {
  id: string;
  /** Shop-local "HH:MM". */
  in: string;
  /** null while open or when auto-closed (missed clock-out). */
  out: string | null;
  out_next_day: boolean;
  source: ShiftSourceKind;
  open: boolean;
  missed_out: boolean;
  edited: boolean;
};

export type AttendanceDay = {
  date: string;
  status: AttendanceStatus;
  /** Shop-local "HH:MM". */
  first_in: string | null;
  /** Shop-local "HH:MM"; null while a shift is open or no real clock-out that day. */
  last_out: string | null;
  /** "Working": closed shifts with a real clock-out. */
  worked_seconds: number;
  /** "Break": gaps between shifts that day. */
  break_seconds: number;
  /** "Total": last real clock-out − first clock-in; null while open / no real clock-out. */
  total_seconds: number | null;
  shifts: number;
  open: boolean;
  missed_out: boolean;
  sources: ShiftSourceKind[];
  punches: DayPunch[];
  /** The day's shifts in clock-in order ([] from an older server). */
  entries: DayEntry[];
  late_minutes: number | null;
  early_minutes: number | null;
};

export type ReportRules = {
  work_start: string | null;
  work_end: string | null;
  late_grace_minutes: number;
  half_day_minutes: number | null;
};

export type AttendanceReportRow = {
  user_id: string;
  username: string;
  role: string;
  is_active: boolean;
  device_user_id: string;
  /** Effective shift for this person (own times or the shop's). */
  work_start: string | null;
  work_end: string | null;
  /** Dates with status present / half_day / still_in. */
  days_present: number;
  half_days: number;
  /** Only `absent` (not not_in / upcoming / not_joined). */
  absent_days: number;
  late_days: number;
  early_days: number;
  worked_seconds: number;
  break_seconds: number;
  open_shifts: number;
  missed_punches: number;
  /** Every date from..to. */
  days: Record<string, AttendanceDay>;
};

export type ReportTotals = {
  staff_count: number;
  days_present: number;
  worked_seconds: number;
  half_days: number;
  absent_days: number;
  late_days: number;
  early_days: number;
  missed_punches: number;
  break_seconds: number;
};

export type AttendanceReport = {
  from: string;
  to: string;
  timezone: string;
  /** Shop today. */
  today: string;
  rules: ReportRules;
  /** Every date from..to. */
  days: string[];
  staff: AttendanceReportRow[];
  totals: ReportTotals;
};

/** What the server may send (v1 fields only, or v2): normalised by {@link normalizeReport}. */
export type RawDay = Partial<AttendanceDay>;
export type RawRow = Partial<Omit<AttendanceReportRow, "days">> & {
  user_id: string;
  username: string;
  days?: Record<string, RawDay>;
};
export type RawReport = {
  from: string;
  to: string;
  timezone?: string;
  today?: string;
  rules?: Partial<ReportRules> | null;
  days?: string[];
  staff?: RawRow[];
  totals?: Partial<ReportTotals>;
};

export type ReportScope = { user?: string; branch?: string };

/** One day (`?date=`) or a range (`?from&to`). */
export type ReportFilter = ({ date: string } | { from: string; to: string }) & ReportScope;

export type ReportExport = "daily" | "summary";

/** The API refuses longer ranges (`validation_error`). */
export const REPORT_MAX_DAYS = 31;

/** Day view refresh while today is shown. */
export const DAY_POLL_MS = 60_000;

// ---------------------------------------------------------------------------
// API
// ---------------------------------------------------------------------------

function rangeOf(f: ReportFilter): { from: string; to: string } {
  return "date" in f ? { from: f.date, to: f.date } : { from: f.from, to: f.to };
}

/** Query string for the report (and its CSV exports). */
export function reportQuery(f: ReportFilter, exportKind?: ReportExport): string {
  const q = new URLSearchParams();
  if ("date" in f) {
    q.set("date", f.date);
  } else {
    q.set("from", f.from);
    q.set("to", f.to);
  }
  if (f.user) q.set("user", f.user);
  if (f.branch) q.set("branch", f.branch);
  if (exportKind) q.set("export", exportKind);
  return q.toString();
}

export async function fetchAttendanceReport(f: ReportFilter): Promise<AttendanceReport> {
  const raw = await api<RawReport>(`/shifts/report/?${reportQuery(f)}`);
  return normalizeReport(raw);
}

/** "attendance-2026-10-01-to-2026-10-27[-summary].csv" — the server's name, when it sends none. */
export function fallbackCsvName(f: ReportFilter, kind: ReportExport): string {
  const { from, to } = rangeOf(f);
  return `attendance-${from}-to-${to}${kind === "summary" ? "-summary" : ""}.csv`;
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
// Normalising (a v1 server, or missing fields, still renders)
// ---------------------------------------------------------------------------

function num(v: unknown, fallback = 0): number {
  return typeof v === "number" && Number.isFinite(v) ? v : fallback;
}

function numOrNull(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function strOrNull(v: unknown): string | null {
  return typeof v === "string" && v ? v : null;
}

/** Status for a day the server sent without one (v1): shifts → present / still in, else by date. */
function deriveStatus(raw: RawDay, date: string, today: string): AttendanceStatus {
  const shifts = num(raw.shifts);
  if (shifts > 0 || raw.first_in) return raw.open ? "still_in" : "present";
  if (date < today) return "absent";
  if (date === today) return "not_in";
  return "upcoming";
}

export function normalizeDay(raw: RawDay | undefined, date: string, today: string): AttendanceDay {
  const r: RawDay = raw ?? {};
  const punches = Array.isArray(r.punches)
    ? r.punches.filter((p): p is DayPunch => !!p && typeof p.time === "string")
    : [];
  const entries = Array.isArray(r.entries)
    ? r.entries.filter((e): e is DayEntry => !!e && typeof e.id === "string" && typeof e.in === "string")
    : [];
  return {
    date,
    status: r.status ?? deriveStatus(r, date, today),
    first_in: strOrNull(r.first_in),
    last_out: strOrNull(r.last_out),
    worked_seconds: num(r.worked_seconds),
    break_seconds: num(r.break_seconds),
    total_seconds: numOrNull(r.total_seconds),
    shifts: num(r.shifts),
    open: !!r.open,
    missed_out: !!r.missed_out,
    sources: Array.isArray(r.sources) ? r.sources : [],
    punches,
    entries,
    late_minutes: numOrNull(r.late_minutes),
    early_minutes: numOrNull(r.early_minutes),
  };
}

export function normalizeReport(raw: RawReport): AttendanceReport {
  const today = raw.today || todayYmd();
  const days = raw.days && raw.days.length > 0 ? raw.days : datesBetween(raw.from, raw.to);
  const staff: AttendanceReportRow[] = (raw.staff ?? []).map((r) => {
    const byDate: Record<string, AttendanceDay> = {};
    for (const d of days) byDate[d] = normalizeDay(r.days?.[d], d, today);
    const list = Object.values(byDate);
    const count = (s: AttendanceStatus) => list.filter((d) => d.status === s).length;
    return {
      user_id: r.user_id,
      username: r.username,
      role: r.role ?? "",
      is_active: r.is_active ?? true,
      device_user_id: r.device_user_id ?? "",
      work_start: strOrNull(r.work_start),
      work_end: strOrNull(r.work_end),
      days_present: num(r.days_present, count("present") + count("half_day") + count("still_in")),
      half_days: num(r.half_days, count("half_day")),
      absent_days: num(r.absent_days, count("absent")),
      late_days: num(r.late_days, list.filter((d) => (d.late_minutes ?? 0) > 0).length),
      early_days: num(r.early_days, list.filter((d) => (d.early_minutes ?? 0) > 0).length),
      worked_seconds: num(r.worked_seconds),
      break_seconds: num(r.break_seconds),
      open_shifts: num(r.open_shifts),
      missed_punches: num(r.missed_punches),
      days: byDate,
    };
  });
  const sum = (pick: (row: AttendanceReportRow) => number) => staff.reduce((t, row) => t + pick(row), 0);
  const t = raw.totals ?? {};
  return {
    from: raw.from,
    to: raw.to,
    timezone: raw.timezone ?? "",
    today,
    rules: {
      work_start: strOrNull(raw.rules?.work_start),
      work_end: strOrNull(raw.rules?.work_end),
      late_grace_minutes: num(raw.rules?.late_grace_minutes),
      half_day_minutes: numOrNull(raw.rules?.half_day_minutes),
    },
    days,
    staff,
    totals: {
      staff_count: num(t.staff_count, staff.length),
      days_present: num(t.days_present, sum((r) => r.days_present)),
      worked_seconds: num(t.worked_seconds, sum((r) => r.worked_seconds)),
      half_days: num(t.half_days, sum((r) => r.half_days)),
      absent_days: num(t.absent_days, sum((r) => r.absent_days)),
      late_days: num(t.late_days, sum((r) => r.late_days)),
      early_days: num(t.early_days, sum((r) => r.early_days)),
      missed_punches: num(t.missed_punches, sum((r) => r.missed_punches)),
      break_seconds: num(t.break_seconds, sum((r) => r.break_seconds)),
    },
  };
}

// ---------------------------------------------------------------------------
// Text and colours
// ---------------------------------------------------------------------------

/** "7h 30m", "45m", "0m" — same style as the Today tab. Rounded to the nearest minute. */
export function formatWorked(seconds: number | null | undefined): string {
  const sec = typeof seconds === "number" && Number.isFinite(seconds) && seconds > 0 ? seconds : 0;
  const minutes = Math.round(sec / 60);
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
}

/** A table cell for a duration: "—" for none (null, or 0 when `blankZero`). */
export function durationCell(seconds: number | null | undefined, blankZero = true): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "—";
  if (blankZero && seconds <= 0) return "—";
  return formatWorked(seconds);
}

/** "12m", "1h 5m" for late / early minutes. */
export function minutesText(minutes: number): string {
  const m = Math.max(0, Math.round(minutes));
  return m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m}m`;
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

/** "9 AM", "9:30 AM" — the short form for shift times. */
export function compactTime(hhmm: string): string {
  const full = hhmmTo12h(hhmm, "");
  return full.replace(/:00 /, " ");
}

/** "9 AM – 6 PM" (" (next day)" when the end is not after the start); "" when not set. */
export function shiftText(start: string | null | undefined, end: string | null | undefined, markNextDay = false): string {
  if (!start || !end) return "";
  const night = markNextDay && end <= start ? " (next day)" : "";
  return `${compactTime(start)} – ${compactTime(end)}${night}`;
}

export type Tone = "ok" | "warn" | "info" | "bad" | "muted" | "faint";

const STATUS_TEXT: Record<AttendanceStatus, string> = {
  present: "Present",
  half_day: "Half day",
  still_in: "Still in",
  absent: "Absent",
  not_in: "Not in yet",
  upcoming: "Upcoming",
  not_joined: "Not joined",
};

const STATUS_TONE: Record<AttendanceStatus, Tone> = {
  present: "ok",
  half_day: "warn",
  still_in: "info",
  absent: "bad",
  not_in: "muted",
  upcoming: "faint",
  not_joined: "faint",
};

export function statusLabel(status: AttendanceStatus): string {
  return STATUS_TEXT[status] ?? status;
}

export function statusTone(status: AttendanceStatus): Tone {
  return STATUS_TONE[status] ?? "muted";
}

/** Days the person wasn't expected (shown very muted, left out of the day table). */
export function isQuietStatus(status: AttendanceStatus): boolean {
  return status === "upcoming" || status === "not_joined";
}

export type DayChip = { label: string; tone: Tone };

/** Status, then "Late 12m", "Early 20m" and "Missed clock-out" when they apply. */
export function dayChips(day: Pick<AttendanceDay, "status" | "late_minutes" | "early_minutes" | "missed_out">): DayChip[] {
  const chips: DayChip[] = [{ label: statusLabel(day.status), tone: statusTone(day.status) }];
  if ((day.late_minutes ?? 0) > 0) chips.push({ label: `Late ${minutesText(day.late_minutes ?? 0)}`, tone: "warn" });
  if ((day.early_minutes ?? 0) > 0) chips.push({ label: `Early ${minutesText(day.early_minutes ?? 0)}`, tone: "warn" });
  if (day.missed_out) chips.push({ label: "Missed clock-out", tone: "bad" });
  return chips;
}

const SOURCE_LABELS: Record<ShiftSourceKind, string> = {
  manual: "POS",
  biometric: "Fingerprint",
  admin: "Added by admin",
  request: "Request",
};

export function sourceLabel(source: ShiftSourceKind): string {
  return SOURCE_LABELS[source] ?? "POS";
}

/** "9:02 AM in · Fingerprint", "1:10 AM out · POS (next day)". */
export function punchLine(p: DayPunch): string {
  return `${hhmmTo12h(p.time)} ${p.kind} · ${sourceLabel(p.source)}${p.next_day ? " (next day)" : ""}`;
}

// ---------------------------------------------------------------------------
// Running time ("so far") for someone still in today
// ---------------------------------------------------------------------------

export function hhmmToMinutes(hhmm: string): number | null {
  const m = /^(\d{1,2}):(\d{2})$/.exec(hhmm.trim());
  if (!m) return null;
  const h = Number(m[1]);
  const min = Number(m[2]);
  return h <= 23 && min <= 59 ? h * 60 + min : null;
}

/** The shop's current time as "HH:MM". */
export function shopNowHHMM(timeZone: string = tenantTimeZone(), now: Date = new Date()): string {
  try {
    const parts = new Intl.DateTimeFormat("en-GB", {
      timeZone,
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).formatToParts(now);
    const hour = parts.find((p) => p.type === "hour")?.value ?? "00";
    const minute = parts.find((p) => p.type === "minute")?.value ?? "00";
    return `${hour}:${minute}`;
  } catch {
    return `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
  }
}

/**
 * Working time including the shift still open right now: closed shifts + (now − last clock-in).
 * Only for today's still-in days whose open shift started today; null otherwise.
 */
export function runningWorkedSeconds(
  day: Pick<AttendanceDay, "status" | "date" | "worked_seconds" | "punches">,
  today: string,
  nowHHMM: string,
): number | null {
  if (day.status !== "still_in" || day.date !== today) return null;
  const last = day.punches[day.punches.length - 1];
  if (!last || last.kind !== "in" || last.next_day) return null;
  const start = hhmmToMinutes(last.time);
  const now = hhmmToMinutes(nowHHMM);
  if (start === null || now === null || now < start) return null;
  return day.worked_seconds + (now - start) * 60;
}

// ---------------------------------------------------------------------------
// Counts
// ---------------------------------------------------------------------------

export type DayCounts = {
  present: number;
  halfDay: number;
  absent: number;
  stillIn: number;
  notIn: number;
  late: number;
  missedOut: number;
};

/** Counts for one date across the rows (the line under the day table). */
export function dayCounts(rows: Pick<AttendanceReportRow, "days">[], date: string): DayCounts {
  const c: DayCounts = { present: 0, halfDay: 0, absent: 0, stillIn: 0, notIn: 0, late: 0, missedOut: 0 };
  for (const r of rows) {
    const d = r.days[date];
    if (!d) continue;
    if (d.status === "present") c.present += 1;
    else if (d.status === "half_day") c.halfDay += 1;
    else if (d.status === "absent") c.absent += 1;
    else if (d.status === "still_in") c.stillIn += 1;
    else if (d.status === "not_in") c.notIn += 1;
    if ((d.late_minutes ?? 0) > 0) c.late += 1;
    if (d.missed_out) c.missedOut += 1;
  }
  return c;
}

/** "Present 3 · Half day 1 · Absent 1 · Still in 1 · Late 2" (+ "Not in yet", "Missed clock-out" when any). */
export function dayCountsText(c: DayCounts): string {
  const parts = [
    `Present ${c.present}`,
    `Half day ${c.halfDay}`,
    `Absent ${c.absent}`,
    `Still in ${c.stillIn}`,
    `Late ${c.late}`,
  ];
  if (c.notIn > 0) parts.push(`Not in yet ${c.notIn}`);
  if (c.missedOut > 0) parts.push(`Missed clock-out ${c.missedOut}`);
  return parts.join(" · ");
}

/** "Present 24 · Half day 1 · Absent 2 · Late 3 · Hours 251h 0m · Missed outs 1" for a range. */
export function rangeTotalsText(t: ReportTotals): string {
  return [
    `Present ${t.days_present}`,
    `Half day ${t.half_days}`,
    `Absent ${t.absent_days}`,
    `Late ${t.late_days}`,
    `Hours ${formatWorked(t.worked_seconds)}`,
    `Missed outs ${t.missed_punches}`,
  ].join(" · ");
}

// ---------------------------------------------------------------------------
// Dates and ranges
// ---------------------------------------------------------------------------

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

export type DayGridRow = { date: string; day: AttendanceDay };

/** Every date of the report for one person (the Summary's click-through). */
export function dayGrid(report: Pick<AttendanceReport, "days">, row: Pick<AttendanceReportRow, "days">): DayGridRow[] {
  return report.days.filter((date) => row.days[date]).map((date) => ({ date, day: row.days[date] }));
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

export type StaffOption = { id: string; username: string };

/** Staff picker options, merged from report rows seen so far, sorted by name. */
export function mergeStaffOptions(prev: StaffOption[], rows: Pick<AttendanceReportRow, "user_id" | "username">[]): StaffOption[] {
  const byId = new Map(prev.map((o) => [o.id, o]));
  for (const r of rows) byId.set(r.user_id, { id: r.user_id, username: r.username });
  return [...byId.values()].sort((a, b) => a.username.localeCompare(b.username));
}

function fmtYmd(ymd: string, opts: Intl.DateTimeFormatOptions): string {
  const t = ymdToUtc(ymd);
  if (t === null) return ymd;
  return new Date(t).toLocaleDateString("en-IN", { ...opts, timeZone: "UTC" });
}

/** "1 Oct – 27 Oct 2026" style period text from two shop dates (no time zone maths). */
export function periodText(from: string, to: string): string {
  if (from === to) return fmtYmd(from, { day: "numeric", month: "short", year: "numeric" });
  const sameYear = from.slice(0, 4) === to.slice(0, 4);
  const start = fmtYmd(from, sameYear ? { day: "numeric", month: "short" } : { day: "numeric", month: "short", year: "numeric" });
  return `${start} – ${fmtYmd(to, { day: "numeric", month: "short", year: "numeric" })}`;
}

/** "Mon, 27 Oct" — a row label in a person's day list. */
export function dayRowLabel(ymd: string): string {
  return fmtYmd(ymd, { weekday: "short", day: "numeric", month: "short" });
}

/** Rows of the day table: people expected that day first (as sent), quiet ones left out. */
export function dayTableRows(rows: AttendanceReportRow[], date: string): { shown: AttendanceReportRow[]; hidden: number } {
  const shown: AttendanceReportRow[] = [];
  let hidden = 0;
  for (const r of rows) {
    const d = r.days[date];
    if (!d || isQuietStatus(d.status)) hidden += 1;
    else shown.push(r);
  }
  return { shown, hidden };
}
