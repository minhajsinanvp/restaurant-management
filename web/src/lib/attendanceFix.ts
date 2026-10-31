/**
 * Attendance fixes and staff requests (Admin → Attendance → Day / Requests, Admin → Staff shifts).
 * Contract: docs/v2/types/staff-shifts.md § Staff app attendance, requests and admin fixes —
 * owner / manager add, change, remove and put back a person's shifts; staff ask from the phone app
 * and the owner / manager approves or turns the request down here.
 *
 * API calls and types, plus pure helpers (texts, form checks) so they can be unit tested.
 */

import { api, apiEnvelope } from "@/lib/admin/api";
import { hhmmTo12h, sourceLabel, type DayEntry } from "@/lib/attendanceReport";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type RequestKind = "add" | "remove";
export type RequestStatus = "waiting" | "approved" | "rejected" | "cancelled";
export type RequestFilter = RequestStatus | "all";

export type AttendanceRequestRow = {
  id: string;
  user_id: string;
  username: string;
  role: string;
  kind: RequestKind;
  status: RequestStatus;
  /** Shop date of the clock-in. */
  date: string;
  /** Shop-local "HH:MM". */
  in_time: string;
  out_time: string | null;
  out_next_day: boolean;
  /** remove: the shift; add: the shift made on approval. */
  shift_id: string | null;
  reason: string;
  created_at: string;
  decided_by_name: string | null;
  decided_at: string | null;
  decision_note: string;
};

/** A shift row from `GET /shifts/` (the removed list uses it). */
export type ShiftRow = {
  id: string;
  user: string;
  user_username: string;
  clocked_in_at: string;
  clocked_out_at: string | null;
  source: string;
  removed_at: string | null;
  remove_reason: string;
  removed_by_username: string | null;
};

/** Times as the API takes them: shop date + "HH:MM"; out null = still in (today only). */
export type ShiftTimes = { date: string; in_time: string; out_time: string | null };

// ---------------------------------------------------------------------------
// API
// ---------------------------------------------------------------------------

export async function fetchRequests(status: RequestFilter): Promise<{ rows: AttendanceRequestRow[]; waiting: number }> {
  const { data, meta } = await apiEnvelope<AttendanceRequestRow[]>(`/shifts/requests/?status=${status}`);
  return { rows: data, waiting: typeof meta.waiting === "number" ? meta.waiting : 0 };
}

/** Just the waiting count (tab badge). */
export async function fetchWaitingCount(): Promise<number> {
  const { meta } = await apiEnvelope<AttendanceRequestRow[]>("/shifts/requests/?status=waiting&limit=1");
  return typeof meta.waiting === "number" ? meta.waiting : 0;
}

export function approveRequest(id: string, note = ""): Promise<AttendanceRequestRow> {
  return api<AttendanceRequestRow>(`/shifts/requests/${id}/approve/`, { method: "POST", body: { note } });
}

export function rejectRequest(id: string, note = ""): Promise<AttendanceRequestRow> {
  return api<AttendanceRequestRow>(`/shifts/requests/${id}/reject/`, { method: "POST", body: { note } });
}

export function addShift(body: ShiftTimes & { user: string; reason: string }): Promise<ShiftRow> {
  return api<ShiftRow>("/shifts/", { method: "POST", body });
}

export function editShift(id: string, body: ShiftTimes & { reason: string }): Promise<ShiftRow> {
  return api<ShiftRow>(`/shifts/${id}/`, { method: "PATCH", body });
}

export function removeShift(id: string, reason: string): Promise<ShiftRow> {
  return api<ShiftRow>(`/shifts/${id}/remove/`, { method: "POST", body: { reason } });
}

export function restoreShift(id: string): Promise<ShiftRow> {
  return api<ShiftRow>(`/shifts/${id}/restore/`, { method: "POST", body: {} });
}

/** Shifts removed (hidden) whose clock-in is on `date`. */
export function fetchRemovedShifts(date: string): Promise<ShiftRow[]> {
  return api<ShiftRow[]>(`/shifts/?mine=0&removed=1&from=${date}&to=${date}`);
}

// ---------------------------------------------------------------------------
// Texts
// ---------------------------------------------------------------------------

export const REQUEST_FILTERS: { id: RequestFilter; label: string }[] = [
  { id: "waiting", label: "Waiting" },
  { id: "approved", label: "Approved" },
  { id: "rejected", label: "Turned down" },
  { id: "all", label: "All" },
];

export function requestKindLabel(kind: RequestKind): string {
  return kind === "add" ? "Add missed shift" : "Remove wrong shift";
}

export function requestStatusLabel(status: RequestStatus): string {
  return { waiting: "Waiting", approved: "Approved", rejected: "Turned down", cancelled: "Cancelled" }[status];
}

/** "Thu 29 Oct" for a shop date (no time zone shift: the date is already the shop's). */
export function shortDate(ymd: string): string {
  const [y, m, d] = ymd.split("-").map(Number);
  if (!y || !m || !d) return ymd;
  const dt = new Date(Date.UTC(y, m - 1, d));
  const day = dt.toLocaleDateString("en-IN", { weekday: "short", timeZone: "UTC" });
  const month = dt.toLocaleDateString("en-IN", { month: "short", timeZone: "UTC" });
  return `${day} ${d} ${month}`;
}

/** "10:00 AM – 7:00 PM", "10:00 PM – 2:00 AM (next day)", "9:00 AM – still in". */
export function spanText(inTime: string, outTime: string | null, outNextDay = false): string {
  if (!outTime) return `${hhmmTo12h(inTime)} – still in`;
  return `${hhmmTo12h(inTime)} – ${hhmmTo12h(outTime)}${outNextDay ? " (next day)" : ""}`;
}

export function requestSpanText(r: Pick<AttendanceRequestRow, "date" | "in_time" | "out_time" | "out_next_day">): string {
  return `${shortDate(r.date)} · ${spanText(r.in_time, r.out_time, r.out_next_day)}`;
}

/** "9:02 AM – 1:30 PM · Fingerprint", "9:00 AM – missed clock-out · Fingerprint · edited". */
export function entryLine(e: DayEntry): string {
  const span = e.open ? spanText(e.in, null) : e.missed_out ? `${hhmmTo12h(e.in)} – missed clock-out` : spanText(e.in, e.out, e.out_next_day);
  return [span, sourceLabel(e.source), e.edited ? "edited" : ""].filter(Boolean).join(" · ");
}

// ---------------------------------------------------------------------------
// Form checks (the server checks again)
// ---------------------------------------------------------------------------

export function reasonProblem(reason: string): string | null {
  const len = reason.trim().length;
  if (len < 3) return "Write a reason (at least 3 letters).";
  if (len > 255) return "Keep the reason under 255 letters.";
  return null;
}

/**
 * Problems with the times before sending: missing in / out, out = in, the future. `stillIn`
 * leaves out empty (only today). An out earlier than the in is the next day.
 */
export function timesProblem(
  t: { date: string; in_time: string; out_time: string; stillIn: boolean },
  today: string,
  nowHHMM: string,
): string | null {
  if (!t.date) return "Pick a date.";
  if (t.date > today) return "The date can’t be in the future.";
  if (!t.in_time) return "Enter the in time.";
  if (t.stillIn) {
    if (t.date !== today) return "Only today’s shift can be left without an out time.";
    if (t.in_time > nowHHMM) return "The in time is later than now.";
    return null;
  }
  if (!t.out_time) return "Enter the out time.";
  if (t.out_time === t.in_time) return "In and out can’t be the same time.";
  if (t.date === today) {
    if (t.in_time > nowHHMM) return "The in time is later than now.";
    if (t.out_time < t.in_time || t.out_time > nowHHMM) return "The out time is later than now.";
  }
  return null;
}

/** True when an out time earlier than the in time means the next day. */
export function outIsNextDay(inTime: string, outTime: string): boolean {
  return !!inTime && !!outTime && outTime < inTime;
}
