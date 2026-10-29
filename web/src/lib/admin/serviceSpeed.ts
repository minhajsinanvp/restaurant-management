/**
 * Reports → Service speed (docs/v2/types/service-speed.md § 3): table time and kitchen time.
 * Types, the call and pure helpers for the tiles (rush hours, change vs the previous period).
 */
import { api } from "./api";

export type HourRow = { hour: number; tables?: number; sends?: number; usual_minutes: number | null };

export type ServiceSpeed = {
  date_from: string;
  date_to: string;
  timezone: string;
  table: {
    tables: number;
    /** Visits dropped: under 5 min or over 4 h (missing on an older API). */
    left_out?: number;
    usual_minutes: number | null;
    compare_usual_minutes: number | null;
    buckets: { under_30: number; m30_60: number; m60_90: number; over_90: number };
    by_hour: HourRow[];
    longest: Array<{
      order_id: string;
      order_number: string;
      table_label: string;
      started_at: string;
      paid_at: string;
      minutes: number;
      bill_total: string;
      waiter: string | null;
    }>;
  };
  kitchen: {
    available: boolean;
    sends: number;
    left_out: number;
    usual_minutes: number | null;
    compare_usual_minutes: number | null;
    on_time_percent: number | null;
    by_hour: HourRow[];
    slow_items: Array<{
      menu_item_id: string;
      name: string;
      normal_minutes: number | null;
      normal_source: "learned" | "set" | null;
      usual_minutes: number | null;
      late_percent: number;
      made: number;
    }>;
  };
};

export function fetchServiceSpeed(from: string, to: string, branch: string): Promise<ServiceSpeed> {
  const params = new URLSearchParams({ from, to, branch: branch || "all" });
  return api<ServiceSpeed>(`/reporting/service-speed/?${params.toString()}`);
}

/** "52 min", "1 h 48 min"; "—" when unknown. Rounded to whole minutes. */
export function minutesText(min: number | null | undefined): string {
  if (min == null || !Number.isFinite(min)) return "—";
  const m = Math.round(min);
  if (m < 60) return `${m} min`;
  return `${Math.floor(m / 60)} h ${m % 60} min`;
}

/** "1–2 pm", "8–9 pm", "12–1 pm", "11 am–12 pm". */
export function hourRange(hour: number): string {
  const label = (h: number) => {
    const hh = ((h + 11) % 12) + 1;
    return { n: hh, ap: h < 12 || h === 24 ? "am" : "pm" };
  };
  const a = label(hour % 24);
  const b = label((hour + 1) % 24);
  return a.ap === b.ap ? `${a.n}–${b.n} ${b.ap}` : `${a.n} ${a.ap}–${b.n} ${b.ap}`;
}

/** Change vs the previous period: fewer minutes is better. null when either side is unknown. */
export function speedDelta(now: number | null, before: number | null): { text: string; good: boolean } | null {
  if (now == null || before == null) return null;
  const d = Math.round(now) - Math.round(before);
  if (d === 0) return { text: "same as the previous period", good: true };
  return { text: `${d < 0 ? "↓" : "↑"} ${Math.abs(d)} min vs the previous period`, good: d < 0 };
}

/** The busiest hour (most tables / sends) inside [from, to) — the lunch or dinner rush tile. */
export function rushHour(rows: readonly HourRow[], from: number, to: number): HourRow | null {
  let best: HourRow | null = null;
  for (const r of rows) {
    if (r.hour < from || r.hour >= to || r.usual_minutes == null) continue;
    const n = r.tables ?? r.sends ?? 0;
    const bestN = best ? (best.tables ?? best.sends ?? 0) : -1;
    if (n > bestN) best = r;
  }
  return best && (best.tables ?? best.sends ?? 0) > 0 ? best : null;
}

/** The hour with the highest usual minutes (ties: the busier one). */
export function slowestHour(rows: readonly HourRow[]): HourRow | null {
  let worst: HourRow | null = null;
  for (const r of rows) {
    if (r.usual_minutes == null || !(r.tables ?? r.sends)) continue;
    if (
      !worst ||
      r.usual_minutes > (worst.usual_minutes ?? 0) ||
      (r.usual_minutes === worst.usual_minutes && (r.tables ?? r.sends ?? 0) > (worst.tables ?? worst.sends ?? 0))
    ) {
      worst = r;
    }
  }
  return worst;
}

/** Hours worth a bar: the ones with any table / send, in order. */
export function busyHours(rows: readonly HourRow[]): HourRow[] {
  return rows.filter((r) => (r.tables ?? r.sends ?? 0) > 0 && r.usual_minutes != null).sort((a, b) => a.hour - b.hour);
}
