/**
 * Reports → Sales → Promoted items: plates ordered while an item was promoted, by the person who
 * took the order (docs/v2/types/promote-item.md § Report). Same query as the staff report.
 */

import type { ApiFn } from "@/lib/bills";
import { formatDateTime, formatTime, todayYmd } from "@/lib/datetime";
import { NOT_RECORDED_LABEL, staffRefName, type StaffRef } from "@/lib/staffRef";

import { qtyLabel } from "./dayReport";

export type PromotedEndReason = "" | "stopped" | "day_end" | "removed";

export type PromotedStaffQty = { user: StaffRef | null; quantity: string };

export type PromotedReportItem = {
  promotion_id: string;
  menu_item_id: string;
  name: string;
  started_at: string;
  /** null = on now. */
  ended_at: string | null;
  end_reason: PromotedEndReason;
  started_by: StaffRef | null;
  stopped_by: StaffRef | null;
  /** Plates ordered while it was on, inside the period ("9.000"). */
  quantity: string;
  /** Most first; `user: null` = not recorded. */
  by_staff: PromotedStaffQty[];
};

export type PromotedReport = {
  date_from: string;
  date_to: string;
  timezone: string;
  branch: { id: string; code: string; name: string } | null;
  branch_scope: "all" | "branch";
  /** Every promotion overlapping the period, newest first. */
  items: PromotedReportItem[];
  /** All items together, most first. */
  by_staff: PromotedStaffQty[];
  total_quantity: string;
};

/** `GET /reporting/promoted/?<query>` where the query is the day report's (date / from / to / branch). */
export function fetchPromotedReport(api: ApiFn, query: string): Promise<PromotedReport> {
  return api<PromotedReport>(`/reporting/promoted/${query ? `?${query}` : ""}`);
}

/** Shown only when the period had a promotion. */
export function hasPromotions(report: Pick<PromotedReport, "items"> | null): report is PromotedReport {
  return Boolean(report && Array.isArray(report.items) && report.items.length > 0);
}

type ReportClock = Pick<PromotedReport, "date_from" | "date_to" | "timezone">;

/**
 * "3:10 pm → 9:40 pm", or "3:10 pm" with `on` (still promoted, shown as "→ now ON"). The start
 * gets its date ("30 Oct, 3:10 pm") on a range of days, or when it began before the report's day.
 * Times in the report's (shop) timezone.
 */
export function promotedTimes(
  item: Pick<PromotedReportItem, "started_at" | "ended_at">,
  report: ReportClock,
): { start: string; end: string | null; on: boolean } {
  // An empty timezone (never expected) leaves the shop's own, never the device's.
  const zone: Intl.DateTimeFormatOptions = report.timezone ? { timeZone: report.timezone } : {};
  const otherDay =
    report.date_from !== report.date_to ||
    todayYmd(report.timezone || undefined, new Date(item.started_at)) !== report.date_from;
  const start = otherDay
    ? formatDateTime(item.started_at, "—", { year: undefined, ...zone })
    : formatTime(item.started_at, "—", zone);
  return {
    start,
    end: item.ended_at ? formatTime(item.ended_at, "—", zone) : null,
    on: item.ended_at === null,
  };
}

/** Small line under the times: who stopped it, or that it ended by itself. */
export function promotedEndNote(item: Pick<PromotedReportItem, "end_reason" | "stopped_by">): string | null {
  if (item.end_reason === "stopped") {
    const name = staffRefName(item.stopped_by);
    if (!name) return "stopped";
    const role = item.stopped_by?.role?.trim();
    return `stopped by ${name}${role ? ` (${role})` : ""}`;
  }
  if (item.end_reason === "day_end") return "ended at day end";
  if (item.end_reason === "removed") return "ended: item removed from the menu";
  return null;
}

/** One person's plates: "Anu" + "5"; the null user is "Not recorded". */
export function staffQtyParts(rows: readonly PromotedStaffQty[]): { key: string; name: string; qty: string }[] {
  return rows.map((row) => ({
    key: row.user?.id ?? "not-recorded",
    name: staffRefName(row.user) ?? NOT_RECORDED_LABEL,
    qty: qtyLabel(row.quantity),
  }));
}

/** "Anu 5 · Rahul 3 · Not recorded 1". */
export function staffQtyText(rows: readonly PromotedStaffQty[]): string {
  return staffQtyParts(rows)
    .map((p) => `${p.name} ${p.qty}`)
    .join(" · ");
}
