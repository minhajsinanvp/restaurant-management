/**
 * Biometric attendance devices (Admin → Attendance → Devices & setup).
 * Contract: docs/v2/types/biometric.md § Shop API — `/api/v1/biometric/`, feature `hr.biometric`,
 * owner / manager only.
 *
 * API calls and types, plus the pure helpers the page uses (labels, grouping, validation) so
 * they can be unit tested without a DOM.
 */

import { api, apiEnvelope, ApiError, API_BASE } from "@/lib/admin/api";
import { tenantTimeZone } from "@/lib/tenantLocale";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type DeviceStatus = "pending" | "active" | "disabled";

export type AttendanceDevice = {
  id: string;
  serial_number: string;
  label: string;
  status: DeviceStatus;
  branch: { id: string; code: string; name: string } | null;
  profile: { code: string; name: string };
  online: boolean;
  last_seen_at: string | null;
  last_ip: string | null;
  last_punch_at: string | null;
  claimed_at: string | null;
  /** What the device reported: pushver, firmware, users, fingerprints, punches, ip. */
  info: Record<string, unknown>;
  pending_commands: number;
};

/** Commands a shop can queue (`POST devices/<id>/commands/`). */
export type DeviceCommandKind = "check" | "reboot" | "query_users" | "push_staff" | "fetch_logs";

export type DeviceUser = { device_user_id: string; name: string; last_seen_at: string | null };

export type AttendanceRules = { double_tap_seconds: number; max_shift_hours: number };

/**
 * Shop work hours (biometric.md § Work hours): late / early / half day on the attendance table.
 * Times are shop-local "HH:MM" (24 h); start and end are set together or both null.
 */
export type WorkHours = {
  work_start: string | null;
  work_end: string | null;
  late_grace_minutes: number;
  half_day_minutes: number | null;
};

/** `GET/PATCH settings/`: punch rules + work hours. */
export type AttendanceSettings = AttendanceRules & WorkHours;

export type AttendanceStaff = {
  id: string;
  username: string;
  role: string;
  is_active: boolean;
  /** "" = not set. */
  device_user_id: string;
  /**
   * When the staff member's fingerprint consent was recorded (DPDP, § Staff consent);
   * null = never given or withdrawn. Staff linked before 2026-10-27 have an ID but null.
   */
  consent_at: string | null;
  /** Own shift times ("HH:MM"); null = the shop's work hours. */
  work_start: string | null;
  work_end: string | null;
};

/** Body of `PUT staff/<user_id>/`. `consent` is left out when nothing changes about it. */
export type StaffDeviceIdBody = { device_user_id: string; consent?: boolean };

export type PunchStatus =
  | "pending"
  | "applied"
  | "unlinked"
  | "duplicate"
  | "out_of_order"
  | "history"
  | "rejected";

export type PunchAction = "in" | "out" | "";

export type AttendancePunch = {
  id: string;
  device_serial: string;
  device_label: string;
  device_user_id: string;
  punch_at: string;
  status: PunchStatus;
  action: PunchAction;
  detail: string;
  user: { id: string; username: string } | null;
  shift: string | null;
  status_code: number | null;
  verify_code: number | null;
};

export type PageInfo = { limit: number; offset: number; count: number; next_offset: number | null };

export type PunchPage = { rows: AttendancePunch[]; page: PageInfo | null };

/** Bounds the API enforces on the shop rules (AttendanceSettings). */
/** Bounds the API enforces on the work-hours rules. */
export const WORK_LIMITS = {
  late_grace_minutes: { min: 0, max: 120 },
  half_day_minutes: { min: 60, max: 720 },
} as const;

export const RULE_LIMITS = {
  double_tap_seconds: { min: 10, max: 1800 },
  max_shift_hours: { min: 4, max: 24 },
} as const;

/** Rows per "Load more" page on the punches list. */
export const PUNCH_PAGE_SIZE = 50;

/** The server the devices push to when the app has no absolute API base (prod default). */
export const DEFAULT_DEVICE_SERVER = "api.meelmate.in";

const BASE = "/biometric";

// ---------------------------------------------------------------------------
// API
// ---------------------------------------------------------------------------

export function listDevices(): Promise<AttendanceDevice[]> {
  return api<AttendanceDevice[]>(`${BASE}/devices/`);
}

export function addDevice(body: {
  serial_number: string;
  label: string;
  branch_id: string | null;
}): Promise<AttendanceDevice> {
  return api<AttendanceDevice>(`${BASE}/devices/`, { method: "POST", body });
}

export function updateDevice(
  id: string,
  patch: { label?: string; branch_id?: string | null; status?: "active" | "disabled" },
): Promise<AttendanceDevice> {
  return api<AttendanceDevice>(`${BASE}/devices/${id}/`, { method: "PATCH", body: patch });
}

/**
 * Release a device back to `pending` (its punches stay with the shop). The API answers
 * 204 with no body; the admin client reads that as a bad response, so accept it here.
 */
export async function removeDevice(id: string): Promise<void> {
  await api<{ id: string; released: boolean }>(`${BASE}/devices/${id}/`, { method: "DELETE" });
}

export async function queueDeviceCommand(
  id: string,
  kind: DeviceCommandKind,
  range?: { from: string; to: string },
): Promise<number> {
  const body = kind === "fetch_logs" && range ? { kind, from: range.from, to: range.to } : { kind };
  const res = await api<{ queued: number }>(`${BASE}/devices/${id}/commands/`, {
    method: "POST",
    body,
  });
  return res.queued;
}

export function listDeviceUsers(id: string): Promise<DeviceUser[]> {
  return api<DeviceUser[]>(`${BASE}/devices/${id}/users/`);
}

export async function getRules(): Promise<AttendanceSettings> {
  return readSettings(await api<Partial<AttendanceSettings> & AttendanceRules>(`${BASE}/settings/`));
}

/** PATCH only what is sent (punch rules, work hours or both). */
export async function saveRules(patch: Partial<AttendanceSettings>): Promise<AttendanceSettings> {
  return readSettings(
    await api<Partial<AttendanceSettings> & AttendanceRules>(`${BASE}/settings/`, { method: "PATCH", body: patch }),
  );
}

/** Per-staff shift times; both null = back to the shop's work hours. → `{staff}`. */
export async function setStaffHours(
  userId: string,
  hours: { work_start: string | null; work_end: string | null },
): Promise<AttendanceStaff> {
  const res = await api<{ staff: AttendanceStaff }>(`${BASE}/staff/${userId}/hours/`, { method: "PUT", body: hours });
  return res.staff;
}

/** Settings with the work-hours fields filled in (an older API sends only the punch rules). */
export function readSettings(raw: Partial<AttendanceSettings> & AttendanceRules): AttendanceSettings {
  return {
    double_tap_seconds: raw.double_tap_seconds,
    max_shift_hours: raw.max_shift_hours,
    work_start: raw.work_start || null,
    work_end: raw.work_end || null,
    late_grace_minutes: typeof raw.late_grace_minutes === "number" ? raw.late_grace_minutes : 0,
    half_day_minutes: typeof raw.half_day_minutes === "number" ? raw.half_day_minutes : null,
  };
}

export function listAttendanceStaff(): Promise<AttendanceStaff[]> {
  return api<AttendanceStaff[]>(`${BASE}/staff/`);
}

/**
 * Set ("" clears) a staff member's device ID. `consent: true` records the staff member's
 * agreement, `consent: false` with "" withdraws it (§ Staff consent). `replayed` = waiting
 * punches now applied.
 */
export function setStaffDeviceId(
  userId: string,
  deviceUserId: string,
  consent?: boolean,
): Promise<{ staff: AttendanceStaff; replayed: number }> {
  const body: StaffDeviceIdBody =
    consent === undefined ? { device_user_id: deviceUserId } : { device_user_id: deviceUserId, consent };
  return api<{ staff: AttendanceStaff; replayed: number }>(`${BASE}/staff/${userId}/`, {
    method: "PUT",
    body,
  });
}

export async function listPunches(filter: {
  status?: PunchStatus;
  offset?: number;
  limit?: number;
}): Promise<PunchPage> {
  const q = new URLSearchParams();
  if (filter.status) q.set("status", filter.status);
  q.set("limit", String(filter.limit ?? PUNCH_PAGE_SIZE));
  q.set("offset", String(filter.offset ?? 0));
  const { data, meta } = await apiEnvelope<AttendancePunch[]>(`${BASE}/events/?${q.toString()}`);
  return { rows: data, page: readPageInfo(meta) };
}

// ---------------------------------------------------------------------------
// Errors
// ---------------------------------------------------------------------------

/** 403 when superadmin has not switched on `hr.biometric` for this shop. */
export function isFeatureDisabled(err: unknown): boolean {
  return err instanceof ApiError && err.status === 403 && err.code === "feature_disabled";
}

/** 409 on PUT staff/<id>/: another staff member already has that device ID. */
export function isDeviceIdTaken(err: unknown): boolean {
  return err instanceof ApiError && err.status === 409 && err.code === "device_id_taken";
}

/** 400 on PUT staff/<id>/: an ID needs the staff member's recorded consent first. */
export function isConsentRequired(err: unknown): boolean {
  return err instanceof ApiError && err.status === 400 && err.code === "consent_required";
}

/** 409 on POST devices/: serial already in this shop or registered to another shop. */
export function isSerialTaken(err: unknown): boolean {
  return err instanceof ApiError && err.status === 409 && err.code === "serial_taken";
}

export function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

// ---------------------------------------------------------------------------
// Pure helpers
// ---------------------------------------------------------------------------

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function toInt(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

/** `meta.pagination` from an envelope, or null when the server sent none. */
export function readPageInfo(meta: Record<string, unknown> | null | undefined): PageInfo | null {
  const p = meta && isRecord(meta.pagination) ? meta.pagination : null;
  if (!p) return null;
  const limit = toInt(p.limit);
  const offset = toInt(p.offset);
  const count = toInt(p.count);
  if (limit === null || offset === null || count === null) return null;
  return { limit, offset, count, next_offset: toInt(p.next_offset) };
}

/** What people call the device: its label, else its serial number. */
export function deviceName(d: Pick<AttendanceDevice, "label" | "serial_number">): string {
  return d.label.trim() || d.serial_number;
}

/** "Firmware 8.0.4.2", "12 users", "9 fingerprints", "340 punches" — only what the device sent. */
export function deviceInfoParts(info: Record<string, unknown> | null | undefined): string[] {
  if (!isRecord(info)) return [];
  const parts: string[] = [];
  const firmware = typeof info.firmware === "string" ? info.firmware.trim() : "";
  if (firmware) parts.push(`Firmware ${firmware}`);
  const counts: [string, string, string][] = [
    ["users", "user", "users"],
    ["fingerprints", "fingerprint", "fingerprints"],
    ["punches", "punch", "punches"],
  ];
  for (const [key, one, many] of counts) {
    const n = toInt(info[key]);
    if (n !== null) parts.push(`${n} ${n === 1 ? one : many}`);
  }
  return parts;
}

/**
 * "just now", "4 min ago", "3 h ago" for the last day; null beyond that (or for a bad /
 * future-skewed time) so the caller shows a full date instead.
 */
export function agoText(iso: string | null | undefined, nowMs: number = Date.now()): string | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return null;
  const sec = Math.round((nowMs - t) / 1000);
  if (sec < -60) return null;
  if (sec < 60) return "just now";
  const min = Math.floor(sec / 60);
  if (min < 60) return `${min} min ago`;
  const hours = Math.floor(min / 60);
  if (hours < 24) return `${hours} h ago`;
  return null;
}

export function deviceStatusLabel(status: DeviceStatus): string {
  if (status === "active") return "Active";
  if (status === "disabled") return "Disabled";
  return "Pending";
}

/** Friendly text for a punch's outcome (Admin → Attendance → Devices & setup → Punches). */
export function punchStatusLabel(p: Pick<AttendancePunch, "status" | "action" | "detail">): string {
  switch (p.status) {
    case "applied":
      if (p.action === "in") return "Clocked in";
      if (p.action === "out") return "Clocked out";
      return "Applied";
    case "unlinked":
      return "Needs linking";
    case "duplicate":
      return "Double tap (ignored)";
    case "out_of_order":
      return "Older than last punch (ignored)";
    case "history":
      return "Before device was added";
    case "rejected":
      return p.detail.trim() || "Rejected";
    case "pending":
      return "Processing";
    default:
      return p.status;
  }
}

export type PunchTone = "ok" | "warn" | "bad" | "muted";

/** Badge colour family for a punch status. */
export function punchTone(status: PunchStatus): PunchTone {
  if (status === "applied") return "ok";
  if (status === "unlinked" || status === "pending") return "warn";
  if (status === "rejected") return "bad";
  return "muted";
}

export type UnlinkedGroup = {
  deviceUserId: string;
  count: number;
  /** Newest punch (rows arrive newest first). */
  latestAt: string;
  oldestAt: string;
  /** Device names the punches came from, in first-seen order. */
  devices: string[];
};

/** "Needs linking" punches grouped by device ID — one Link action covers them all. */
export function groupUnlinked(rows: AttendancePunch[]): UnlinkedGroup[] {
  const groups = new Map<string, UnlinkedGroup>();
  for (const r of rows) {
    if (r.status !== "unlinked") continue;
    const device = r.device_label.trim() || r.device_serial;
    const g = groups.get(r.device_user_id);
    if (!g) {
      groups.set(r.device_user_id, {
        deviceUserId: r.device_user_id,
        count: 1,
        latestAt: r.punch_at,
        oldestAt: r.punch_at,
        devices: device ? [device] : [],
      });
      continue;
    }
    g.count += 1;
    if (Date.parse(r.punch_at) > Date.parse(g.latestAt)) g.latestAt = r.punch_at;
    if (Date.parse(r.punch_at) < Date.parse(g.oldestAt)) g.oldestAt = r.punch_at;
    if (device && !g.devices.includes(device)) g.devices.push(device);
  }
  return [...groups.values()].sort((a, b) => Date.parse(b.latestAt) - Date.parse(a.latestAt));
}

/** One person enrolled on a device, with which device it is (for hints / suggestions). */
export type DeviceUserHint = { deviceUserId: string; name: string; deviceName: string };

/** Flatten `devices/<id>/users/` results into hints, sorted by numeric-aware device ID. */
export function deviceUserHints(
  devices: Pick<AttendanceDevice, "id" | "label" | "serial_number">[],
  usersByDevice: Record<string, DeviceUser[] | undefined>,
): DeviceUserHint[] {
  const out: DeviceUserHint[] = [];
  for (const d of devices) {
    for (const u of usersByDevice[d.id] ?? []) {
      out.push({ deviceUserId: u.device_user_id, name: u.name.trim(), deviceName: deviceName(d) });
    }
  }
  return out.sort(
    (a, b) =>
      a.deviceUserId.localeCompare(b.deviceUserId, undefined, { numeric: true }) ||
      a.deviceName.localeCompare(b.deviceName),
  );
}

/** "ID 7 · RAJU on Counter device" (name omitted when the device has none). */
export function hintText(h: DeviceUserHint): string {
  return h.name ? `ID ${h.deviceUserId} · ${h.name} on ${h.deviceName}` : `ID ${h.deviceUserId} on ${h.deviceName}`;
}

/** Hints for one device ID, e.g. to say who is enrolled as that ID. */
export function hintsForId(hints: DeviceUserHint[], deviceUserId: string): DeviceUserHint[] {
  const id = deviceUserId.trim();
  return id ? hints.filter((h) => h.deviceUserId === id) : [];
}

function nameKey(s: string): string {
  return s.toLowerCase().replace(/[^a-z0-9]/g, "");
}

/**
 * A device ID whose enrolled name matches this staff member's username (ignoring case,
 * spaces and punctuation), not already used by another staff member. Null when none or
 * when more than one ID matches.
 */
export function suggestDeviceId(
  username: string,
  hints: DeviceUserHint[],
  takenIds: Iterable<string>,
): string | null {
  const key = nameKey(username);
  if (!key) return null;
  const taken = new Set(takenIds);
  const ids = new Set(
    hints.filter((h) => h.name && nameKey(h.name) === key && !taken.has(h.deviceUserId)).map((h) => h.deviceUserId),
  );
  return ids.size === 1 ? [...ids][0] : null;
}

/**
 * The active staff member (id) whose username matches the name a device has for this
 * device ID — to preselect "Link to staff". Null when none or ambiguous.
 */
export function suggestStaffForId(
  deviceUserId: string,
  hints: DeviceUserHint[],
  staff: Pick<AttendanceStaff, "id" | "username" | "is_active">[],
): string | null {
  const names = new Set(
    hintsForId(hints, deviceUserId)
      .map((h) => nameKey(h.name))
      .filter(Boolean),
  );
  if (names.size === 0) return null;
  const matches = staff.filter((s) => s.is_active && names.has(nameKey(s.username)));
  return matches.length === 1 ? matches[0].id : null;
}

const DEVICE_USER_ID_RE = /^[A-Za-z0-9]{1,32}$/;
const SERIAL_RE = /^[A-Za-z0-9_-]{4,40}$/;

/** Device IDs are letters and digits, up to 32 ("" clears). Null when valid. */
export function deviceIdError(value: string): string | null {
  const v = value.trim();
  if (!v) return null;
  return DEVICE_USER_ID_RE.test(v) ? null : "Letters and digits only, up to 32.";
}

export function normalizeSerial(value: string): string {
  return value.trim().toUpperCase();
}

/** Null when the serial number looks right. */
export function serialError(value: string): string | null {
  const v = normalizeSerial(value);
  if (!v) return "Enter the serial number.";
  return SERIAL_RE.test(v) ? null : "4 to 40 letters, digits, - or _ (no spaces).";
}

/** Null when both rules are whole numbers in range. */
export function rulesError(rules: AttendanceRules): string | null {
  const { double_tap_seconds: tap, max_shift_hours: hours } = rules;
  const t = RULE_LIMITS.double_tap_seconds;
  const h = RULE_LIMITS.max_shift_hours;
  if (!Number.isInteger(tap) || tap < t.min || tap > t.max) {
    return `Double-tap window must be ${t.min}–${t.max} seconds.`;
  }
  if (!Number.isInteger(hours) || hours < h.min || hours > h.max) {
    return `Longest shift must be ${h.min}–${h.max} hours.`;
  }
  return null;
}

const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]", "::1", "0.0.0.0"]);

/**
 * Host name to type into the device's "Server address". Taken from the app's API base when
 * it is an absolute, public URL (prod `https://api.meelmate.in/api/v1`, staging's own host);
 * relative or local bases fall back to {@link DEFAULT_DEVICE_SERVER}.
 */
export function deviceServerHost(apiBase: string = API_BASE): string {
  try {
    const url = new URL(apiBase);
    const host = url.hostname.toLowerCase();
    if (!host || LOCAL_HOSTS.has(host) || host.endsWith(".localhost") || host.endsWith(".test")) {
      return DEFAULT_DEVICE_SERVER;
    }
    return host;
  } catch {
    return DEFAULT_DEVICE_SERVER;
  }
}

/** Toast after queueing a device command. */
export function commandQueuedMessage(
  kind: DeviceCommandKind,
  queued: number,
  device: Pick<AttendanceDevice, "label" | "serial_number" | "online">,
): string {
  const name = deviceName(device);
  const when = device.online
    ? "It runs on the device's next check-in (within a minute or so)."
    : `${name} is offline, so it runs when the device connects again.`;
  switch (kind) {
    case "push_staff":
      if (queued === 0) return "No active staff have a device ID yet. Set device IDs below first.";
      return `Sending ${queued} staff ${queued === 1 ? "name" : "names"} to ${name}. ${when}`;
    case "query_users":
      return `Asked ${name} for its user list. ${when}`;
    case "reboot":
      return `Restart sent to ${name}. ${when}`;
    case "fetch_logs":
      return `Asked ${name} to send its punches again. ${when}`;
    default:
      return `Check sent to ${name}. ${when}`;
  }
}

/** Toast after linking a device ID to a staff member. */
export function linkedMessage(username: string, deviceUserId: string, replayed: number): string {
  const base = `Device ID ${deviceUserId} is now ${username}.`;
  if (replayed <= 0) return base;
  return `${base} ${replayed} waiting ${replayed === 1 ? "punch was" : "punches were"} applied.`;
}

// ---------------------------------------------------------------------------
// Staff consent (DPDP) — biometric.md § Staff consent
// ---------------------------------------------------------------------------

/** What the owner ticks (and the confirm dialog says) before a staff member gets a device ID. */
export function consentSentence(name: string): string {
  const who = name.trim() || "This staff member";
  return `${who} agreed to use their fingerprint for attendance. The fingerprint stays on the device; MeelMate never gets it.`;
}

/**
 * - `given`: consent is active.
 * - `missing`: has a device ID but no consent on record (linked before consent existed).
 * - `none`: no device ID and no consent.
 */
export type ConsentState = "given" | "missing" | "none";

export function consentState(m: Pick<AttendanceStaff, "device_user_id" | "consent_at">): ConsentState {
  if (m.consent_at) return "given";
  return m.device_user_id ? "missing" : "none";
}

/** Setting this (new) ID needs the consent tick: no active consent yet. */
export function consentTickNeeded(
  m: Pick<AttendanceStaff, "device_user_id" | "consent_at">,
  value: string,
): boolean {
  const v = value.trim();
  return v !== "" && v !== m.device_user_id && !m.consent_at;
}

/** Clearing the ID of someone with active consent offers "Also withdraw consent". */
export function withdrawOffered(
  m: Pick<AttendanceStaff, "device_user_id" | "consent_at">,
  value: string,
): boolean {
  return value.trim() === "" && m.device_user_id !== "" && !!m.consent_at;
}

/**
 * The PUT body for saving a device ID from the staff list:
 * - a new ID for someone without consent → `consent: true` when ticked (else the server
 *   answers `consent_required`, which the caller should stop first);
 * - clearing with "Also withdraw consent" ticked → `consent: false`;
 * - anything else → just the ID (consent unchanged).
 */
export function staffDeviceIdBody(
  m: Pick<AttendanceStaff, "device_user_id" | "consent_at">,
  value: string,
  ticks: { consent?: boolean; withdraw?: boolean } = {},
): StaffDeviceIdBody {
  const v = value.trim();
  if (v) {
    return !m.consent_at && ticks.consent ? { device_user_id: v, consent: true } : { device_user_id: v };
  }
  return ticks.withdraw && m.consent_at ? { device_user_id: "", consent: false } : { device_user_id: "" };
}

/** "27 Oct 2026" in the shop's time zone (consent date on the staff list). */
export function consentDateText(iso: string | null | undefined, timeZone: string = tenantTimeZone()): string {
  if (!iso) return "";
  const t = new Date(iso);
  if (Number.isNaN(t.getTime())) return "";
  try {
    return t.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone });
  } catch {
    return t.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
  }
}

/** Toast after a save that also changed consent (null when consent did not change). */
export function consentToast(username: string, body: StaffDeviceIdBody): string | null {
  if (body.consent === true) return `Consent recorded for ${username}.`;
  if (body.consent === false) return `Consent withdrawn for ${username}.`;
  return null;
}

// ---------------------------------------------------------------------------
// Work hours (biometric.md § Work hours)
// ---------------------------------------------------------------------------

const HHMM_RE = /^([01]\d|2[0-3]):[0-5]\d$/;

/** "9:00" → "09:00"; "" stays ""; anything else is returned trimmed (and fails the check). */
export function normalizeHHMM(value: string): string {
  const v = value.trim();
  const m = /^(\d{1,2}):(\d{2})(?::\d{2})?$/.exec(v);
  return m ? `${m[1].padStart(2, "0")}:${m[2]}` : v;
}

/**
 * Null when a start / end pair is fine: both empty (no shift times) or two different valid
 * times. End before start is fine (the shift ends the next day).
 */
export function workTimesError(start: string, end: string): string | null {
  const a = normalizeHHMM(start);
  const b = normalizeHHMM(end);
  if (!a && !b) return null;
  if (!a || !b) return "Set both a start and an end time, or leave both empty.";
  if (!HHMM_RE.test(a) || !HHMM_RE.test(b)) return "Use times like 09:00 and 18:00.";
  if (a === b) return "Start and end can't be the same time.";
  return null;
}

/** The shift ends the next day (end before start, e.g. 16:00–01:00). */
export function endsNextDay(start: string, end: string): boolean {
  const a = normalizeHHMM(start);
  const b = normalizeHHMM(end);
  return HHMM_RE.test(a) && HHMM_RE.test(b) && b < a;
}

/** "4" / "4.5" hours → minutes; "" → null (no half days); NaN for junk. */
export function halfDayMinutesFromHours(text: string): number | null {
  const v = text.trim();
  if (!v) return null;
  const hours = Number(v);
  return Number.isFinite(hours) ? Math.round(hours * 60) : Number.NaN;
}

/** Minutes → the hours text in the input ("4", "4.5"); "" for none. */
export function halfDayHoursText(minutes: number | null): string {
  if (minutes === null) return "";
  const hours = minutes / 60;
  return Number.isInteger(hours) ? String(hours) : String(Math.round(hours * 100) / 100);
}

/** Null when the work-hours form is fine. */
export function workHoursError(w: WorkHours): string | null {
  const times = workTimesError(w.work_start ?? "", w.work_end ?? "");
  if (times) return times;
  const g = WORK_LIMITS.late_grace_minutes;
  if (!Number.isInteger(w.late_grace_minutes) || w.late_grace_minutes < g.min || w.late_grace_minutes > g.max) {
    return `Late grace must be ${g.min}–${g.max} minutes.`;
  }
  const h = WORK_LIMITS.half_day_minutes;
  if (w.half_day_minutes !== null) {
    if (!Number.isFinite(w.half_day_minutes) || w.half_day_minutes < h.min || w.half_day_minutes > h.max) {
      return `Half day must be between ${h.min / 60} and ${h.max / 60} hours, or empty for no half days.`;
    }
  }
  return null;
}

/** The shift a staff member works: own times when set, else the shop's; null when neither. */
export function effectiveShift(
  staff: Pick<AttendanceStaff, "work_start" | "work_end">,
  shop: Pick<WorkHours, "work_start" | "work_end"> | null,
): { start: string; end: string; own: boolean } | null {
  if (staff.work_start && staff.work_end) return { start: staff.work_start, end: staff.work_end, own: true };
  if (shop?.work_start && shop.work_end) return { start: shop.work_start, end: shop.work_end, own: false };
  return null;
}

// ---------------------------------------------------------------------------
// Page tabs (Admin → Attendance)
// ---------------------------------------------------------------------------

export type AttendanceTab = "day" | "summary" | "requests" | "setup";

const ATTENDANCE_TABS: readonly AttendanceTab[] = ["day", "summary", "requests", "setup"];

/** `?tab=day|summary|requests|setup` → the tab; anything else (or none) → Day. */
export function attendanceTabFromSearch(search: string): AttendanceTab {
  const t = new URLSearchParams(search).get("tab");
  return (ATTENDANCE_TABS as readonly string[]).includes(t ?? "") ? (t as AttendanceTab) : "day";
}
