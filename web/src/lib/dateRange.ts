/**
 * Date ranges for list filters (Bills first; reports later). Dates are "YYYY-MM-DD" in the
 * device's local calendar — the counter sits in the shop, so its day is the shop's day.
 * "" means an open end; { from: "", to: "" } = all dates. Weeks start on Monday.
 */

export type DateRange = { from: string; to: string };

export type RangePresetKey =
  | "all"
  | "today"
  | "yesterday"
  | "this_week"
  | "last_week"
  | "last_7"
  | "this_month"
  | "last_month"
  | "last_30";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTHS_LONG = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

export const ALL_DATES: DateRange = { from: "", to: "" };

const pad = (n: number) => String(n).padStart(2, "0");

export function isoDate(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** Local midnight of a "YYYY-MM-DD" string; null when it isn't a real date. */
export function parseIsoDate(s: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
  if (!m) return null;
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  return isoDate(d) === s ? d : null;
}

export function addDays(d: Date, n: number): Date {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
}

/** Monday of d's week. */
export function startOfWeek(d: Date): Date {
  return addDays(d, -((d.getDay() + 6) % 7));
}

function day(d: Date): Date {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate());
}

export const RANGE_PRESETS: { key: RangePresetKey; label: string; range: (today: Date) => DateRange }[] = [
  { key: "all", label: "All dates", range: () => ALL_DATES },
  { key: "today", label: "Today", range: (t) => ({ from: isoDate(t), to: isoDate(t) }) },
  {
    key: "yesterday",
    label: "Yesterday",
    range: (t) => ({ from: isoDate(addDays(t, -1)), to: isoDate(addDays(t, -1)) }),
  },
  { key: "this_week", label: "This week", range: (t) => ({ from: isoDate(startOfWeek(t)), to: isoDate(t) }) },
  {
    key: "last_week",
    label: "Last week",
    range: (t) => ({ from: isoDate(addDays(startOfWeek(t), -7)), to: isoDate(addDays(startOfWeek(t), -1)) }),
  },
  { key: "last_7", label: "Last 7 days", range: (t) => ({ from: isoDate(addDays(t, -6)), to: isoDate(t) }) },
  {
    key: "this_month",
    label: "This month",
    range: (t) => ({ from: isoDate(new Date(t.getFullYear(), t.getMonth(), 1)), to: isoDate(t) }),
  },
  {
    key: "last_month",
    label: "Last month",
    range: (t) => ({
      from: isoDate(new Date(t.getFullYear(), t.getMonth() - 1, 1)),
      to: isoDate(new Date(t.getFullYear(), t.getMonth(), 0)),
    }),
  },
  { key: "last_30", label: "Last 30 days", range: (t) => ({ from: isoDate(addDays(t, -29)), to: isoDate(t) }) },
];

/** The preset this range is exactly, today (first match in list order), else null. */
export function matchPreset(range: DateRange, today: Date, keys?: readonly RangePresetKey[]): RangePresetKey | null {
  const t = day(today);
  for (const p of RANGE_PRESETS) {
    if (keys && !keys.includes(p.key)) continue;
    const r = p.range(t);
    if (r.from === range.from && r.to === range.to) return p.key;
  }
  return null;
}

/** "24 Oct 2026". */
export function shortDate(d: Date): string {
  return `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
}

export function monthTitle(year: number, month: number): string {
  return `${MONTHS_LONG[month]} ${year}`;
}

/** Human text for a custom range: "24 Oct 2026", "12–18 Oct 2026", "28 Sep – 4 Oct 2026". */
export function customRangeText(range: DateRange): string {
  const a = parseIsoDate(range.from);
  const b = parseIsoDate(range.to);
  if (a && b) {
    if (range.from === range.to) return shortDate(a);
    if (a.getFullYear() !== b.getFullYear()) return `${shortDate(a)} – ${shortDate(b)}`;
    if (a.getMonth() === b.getMonth()) return `${a.getDate()}–${shortDate(b)}`;
    return `${a.getDate()} ${MONTHS[a.getMonth()]} – ${shortDate(b)}`;
  }
  if (a) return `From ${shortDate(a)}`;
  if (b) return `Until ${shortDate(b)}`;
  return "All dates";
}

/** Button text: the preset's name when the range is one, else the dates. */
export function rangeLabel(range: DateRange, today: Date, keys?: readonly RangePresetKey[]): string {
  const key = matchPreset(range, today, keys);
  if (key) return RANGE_PRESETS.find((p) => p.key === key)!.label;
  return customRangeText(range);
}

/** Quick days of the single-day picker. */
export type DayPresetKey = "today" | "yesterday" | "tomorrow";

export const DAY_PRESETS: { key: DayPresetKey; label: string; offset: number }[] = [
  { key: "today", label: "Today", offset: 0 },
  { key: "yesterday", label: "Yesterday", offset: -1 },
  { key: "tomorrow", label: "Tomorrow", offset: 1 },
];

/** Button text of the single-day picker: "Today" / "Yesterday" / "Tomorrow" or "24 Oct 2026". */
export function dayLabel(iso: string, today: Date, placeholder = "Pick a date"): string {
  const d = parseIsoDate(iso);
  if (!d) return placeholder;
  const t = day(today);
  const hit = DAY_PRESETS.find((p) => isoDate(addDays(t, p.offset)) === iso);
  return hit ? hit.label : shortDate(d);
}

/** Two picked days in either order → a range (one day → from = to). */
export function orderedRange(a: string, b: string): DateRange {
  return a <= b ? { from: a, to: b } : { from: b, to: a };
}

/** Weeks (Mon–Sun) of a month; null pads the days of the next / previous month. */
export function monthWeeks(year: number, month: number): (Date | null)[][] {
  const first = new Date(year, month, 1);
  const lead = (first.getDay() + 6) % 7;
  const days = new Date(year, month + 1, 0).getDate();
  const cells: (Date | null)[] = [...Array(lead).fill(null)];
  for (let d = 1; d <= days; d++) cells.push(new Date(year, month, d));
  while (cells.length % 7) cells.push(null);
  const weeks: (Date | null)[][] = [];
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
  return weeks;
}
