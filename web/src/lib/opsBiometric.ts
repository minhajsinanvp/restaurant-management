/**
 * Superadmin → Biometric (`/superadmin/biometric`).
 * Contract: docs/v2/types/biometric.md § Ops / superadmin API — `/api/v1/ops/biometric/`,
 * platform superuser only.
 *
 * API calls and types, plus pure helpers (grouping, PATCH building, labels, error codes) so
 * they can be unit tested without a DOM.
 */

import { api, ApiError } from "@/lib/admin/api";
import { opsApi, type OpsShop } from "@/lib/admin/opsShops";
import { agoText, type AttendanceDevice, type DeviceStatus } from "@/lib/attendance";
import { formatDateTime } from "@/lib/datetime";
import { sameJson, type JsonObject } from "@/lib/jsonSettings";
import type { PrinterMapBranch } from "@/lib/printing";
import { deviceTimeZone } from "@/lib/tenantLocale";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type OpsDeviceShop = { id: string; slug: string; name: string; feature_on: boolean };

export type OpsDeviceRow = AttendanceDevice & {
  /** null = waiting to be added (pending). */
  tenant: OpsDeviceShop | null;
  overrides: JsonObject;
  apply_from: string | null;
  created_at: string;
  /** Punches from this device in the last 7 days. */
  punches_7d: number;
};

export type OpsDeviceDetail = OpsDeviceRow & {
  /** driver defaults ← profile.settings ← overrides. */
  effective_settings: JsonObject;
  device_users: number;
  att_stamp: string;
  op_stamp: string;
};

export type OpsProfile = {
  id: string;
  code: string;
  name: string;
  driver: string;
  driver_label: string;
  settings: JsonObject;
  is_default: boolean;
  notes: string;
  /** The driver DEFAULTS (read-only): what anything left out falls back to. */
  defaults: JsonObject;
  device_count: number;
  created_at: string;
  updated_at: string;
};

export type OpsCommandKind = "check" | "info" | "reboot" | "query_users";

export type CommandStatus = "queued" | "sent" | "done" | "failed" | "expired";

export type OpsDeviceCommand = {
  id: number;
  kind: string;
  payload: JsonObject;
  status: CommandStatus;
  attempts: number;
  sent_at: string | null;
  done_at: string | null;
  return_code: number | null;
  created_at: string;
};

export type DeviceRequestLogRow = {
  id: number;
  serial: string;
  method: string;
  path: string;
  query: string;
  /** Already redacted by the server (no fingerprint templates). */
  body: string;
  response_status: number;
  response_body: string;
  ip: string | null;
  created_at: string;
};

export type OpsDevicePatch = {
  tenant_id?: string | null;
  branch_id?: string | null;
  profile_code?: string;
  overrides?: JsonObject;
  label?: string;
  status?: "active" | "disabled";
};

export type OpsProfileCreate = {
  code: string;
  name: string;
  driver: string;
  settings: JsonObject;
  notes: string;
  is_default: boolean;
};

export type OpsProfilePatch = Partial<Pick<OpsProfile, "name" | "settings" | "notes" | "is_default">>;

/** "" = every status. */
export type OpsStatusFilter = "" | DeviceStatus;

/** Drivers a profile can use. Only the eSSL / ZKTeco push driver exists today. */
export const OPS_DRIVERS: { code: string; label: string }[] = [
  { code: "zk_adms", label: "eSSL / ZKTeco push (ADMS)" },
];

/** Rows in the request log (API default 100, max 300). */
export const REQUEST_LOG_LIMIT = 100;

const BASE = "/ops/biometric";

// ---------------------------------------------------------------------------
// API
// ---------------------------------------------------------------------------

export function opsDevicesQuery(filter: { status?: OpsStatusFilter; q?: string }): string {
  const q = new URLSearchParams();
  if (filter.status) q.set("status", filter.status);
  const text = (filter.q ?? "").trim();
  if (text) q.set("q", text);
  const s = q.toString();
  return s ? `?${s}` : "";
}

export function listOpsDevices(filter: { status?: OpsStatusFilter; q?: string }): Promise<OpsDeviceRow[]> {
  return api<OpsDeviceRow[]>(`${BASE}/devices/${opsDevicesQuery(filter)}`, opsApi);
}

export function getOpsDevice(id: string): Promise<OpsDeviceDetail> {
  return api<OpsDeviceDetail>(`${BASE}/devices/${id}/`, opsApi);
}

export function patchOpsDevice(id: string, patch: OpsDevicePatch): Promise<OpsDeviceDetail> {
  return api<OpsDeviceDetail>(`${BASE}/devices/${id}/`, { ...opsApi, method: "PATCH", body: patch });
}

export async function deleteOpsDevice(id: string): Promise<void> {
  await api<{ id: string; deleted: boolean }>(`${BASE}/devices/${id}/`, { ...opsApi, method: "DELETE" });
}

export function getDeviceRequestLog(id: string, limit: number = REQUEST_LOG_LIMIT): Promise<DeviceRequestLogRow[]> {
  return api<DeviceRequestLogRow[]>(`${BASE}/devices/${id}/log/?limit=${limit}`, opsApi);
}

export function listOpsDeviceCommands(id: string): Promise<OpsDeviceCommand[]> {
  return api<OpsDeviceCommand[]>(`${BASE}/devices/${id}/commands/`, opsApi);
}

export async function queueOpsCommand(id: string, kind: OpsCommandKind): Promise<number> {
  const res = await api<{ queued: number }>(`${BASE}/devices/${id}/commands/`, {
    ...opsApi,
    method: "POST",
    body: { kind },
  });
  return res.queued;
}

export function listOpsProfiles(): Promise<OpsProfile[]> {
  return api<OpsProfile[]>(`${BASE}/profiles/`, opsApi);
}

export function createOpsProfile(body: OpsProfileCreate): Promise<OpsProfile> {
  return api<OpsProfile>(`${BASE}/profiles/`, { ...opsApi, method: "POST", body });
}

export function updateOpsProfile(id: string, patch: OpsProfilePatch): Promise<OpsProfile> {
  return api<OpsProfile>(`${BASE}/profiles/${id}/`, { ...opsApi, method: "PATCH", body: patch });
}

export async function deleteOpsProfile(id: string): Promise<void> {
  await api<unknown>(`${BASE}/profiles/${id}/`, { ...opsApi, method: "DELETE" });
}

/** Every shop (the shop picker when assigning a device). */
export function listOpsShops(): Promise<OpsShop[]> {
  return api<OpsShop[]>("/ops/tenants/", opsApi);
}

/**
 * A shop's branches for the branch picker. The ops API has no branch list of its own; the
 * printer map (`/ops/tenants/<id>/printer-map/`, any shop) carries `branches`.
 */
export async function listOpsShopBranches(tenantId: string): Promise<PrinterMapBranch[]> {
  const map = await api<{ branches?: PrinterMapBranch[] }>(`/ops/tenants/${tenantId}/printer-map/`, opsApi);
  return Array.isArray(map.branches) ? map.branches : [];
}

// ---------------------------------------------------------------------------
// Errors
// ---------------------------------------------------------------------------

function isCode(err: unknown, status: number, code: string): boolean {
  return err instanceof ApiError && err.status === status && err.code === code;
}

/** 409: the device is in another shop — release it first (its punches stay there). */
export function isReleaseFirst(err: unknown): boolean {
  return isCode(err, 409, "release_first");
}

/** 409 on DELETE device: only a pending device with no shop can be deleted. */
export function isDeviceInUse(err: unknown): boolean {
  return isCode(err, 409, "device_in_use");
}

/** 409 on DELETE profile: devices use it, or it is the default. */
export function isProfileInUse(err: unknown): boolean {
  return isCode(err, 409, "profile_in_use");
}

export function isValidationError(err: unknown): err is ApiError {
  return err instanceof ApiError && err.status === 400;
}

export function opsErrorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

// ---------------------------------------------------------------------------
// Pure helpers
// ---------------------------------------------------------------------------

export type OpsDeviceGroups = {
  /** Waiting to be added (no shop). */
  pending: OpsDeviceRow[];
  /** In a shop and active. */
  active: OpsDeviceRow[];
  disabled: OpsDeviceRow[];
};

/** Split the list into the page's three sections, keeping the server's order inside each. */
export function groupOpsDevices(rows: OpsDeviceRow[]): OpsDeviceGroups {
  const groups: OpsDeviceGroups = { pending: [], active: [], disabled: [] };
  for (const d of rows) {
    if (d.status === "pending" || !d.tenant) groups.pending.push(d);
    else if (d.status === "disabled") groups.disabled.push(d);
    else groups.active.push(d);
  }
  return groups;
}

/** Only a pending device with no shop (junk / test serial) can be deleted. */
export function canDeleteDevice(d: Pick<OpsDeviceRow, "status" | "tenant">): boolean {
  return d.status === "pending" && !d.tenant;
}

/** Commands go only to a device that is in a shop and active. */
export function canSendCommands(d: Pick<OpsDeviceRow, "status" | "tenant">): boolean {
  return d.status === "active" && !!d.tenant;
}

/** "Nut.Mug (nutmug)" — what operators call a shop. */
export function shopText(shop: Pick<OpsDeviceShop, "name" | "slug"> | null): string {
  if (!shop) return "No shop";
  return shop.name && shop.name !== shop.slug ? `${shop.name} (${shop.slug})` : shop.slug || shop.name;
}

export type OpsDeviceForm = {
  label: string;
  profileCode: string;
  status: "active" | "disabled";
  /** "" = shop default branch. */
  branchId: string;
  overrides: JsonObject;
};

/** The form's starting values from a device. */
export function deviceFormFrom(d: OpsDeviceDetail): OpsDeviceForm {
  return {
    label: d.label,
    profileCode: d.profile.code,
    status: d.status === "disabled" ? "disabled" : "active",
    branchId: d.branch?.id ?? "",
    overrides: d.overrides ?? {},
  };
}

/**
 * PATCH body with only what changed. Status and branch apply to a device in a shop only
 * (the API refuses them otherwise); `branchKnown` = the branch picker was shown, so its
 * value means something.
 */
export function deviceSettingsPatch(
  d: OpsDeviceDetail,
  form: OpsDeviceForm,
  opts: { branchKnown: boolean } = { branchKnown: true },
): OpsDevicePatch {
  const patch: OpsDevicePatch = {};
  const label = form.label.trim();
  if (label !== d.label) patch.label = label;
  if (form.profileCode && form.profileCode !== d.profile.code) patch.profile_code = form.profileCode;
  if (!sameJson(form.overrides, d.overrides ?? {})) patch.overrides = form.overrides;
  if (d.tenant) {
    const status = d.status === "disabled" ? "disabled" : "active";
    if (form.status !== status) patch.status = form.status;
    if (opts.branchKnown && form.branchId !== (d.branch?.id ?? "")) patch.branch_id = form.branchId || null;
  }
  return patch;
}

export function isEmptyPatch(patch: object): boolean {
  return Object.keys(patch).length === 0;
}

/** Profiles a device can switch to: same driver as its current profile. */
export function profilesForDriver(profiles: OpsProfile[], driver: string | null | undefined): OpsProfile[] {
  if (!driver) return profiles;
  return profiles.filter((p) => p.driver === driver);
}

/** The driver of a device's current profile (looked up by code). */
export function driverOfProfile(profiles: OpsProfile[], code: string): string | null {
  return profiles.find((p) => p.code === code)?.driver ?? null;
}

/** Driver defaults for a new profile, taken from any existing profile of that driver. */
export function defaultsForDriver(profiles: OpsProfile[], driver: string): JsonObject | null {
  const hit = profiles.find((p) => p.driver === driver && p.defaults && Object.keys(p.defaults).length > 0);
  return hit ? hit.defaults : null;
}

/** Why a profile can't be deleted (null = it can). */
export function profileDeleteBlock(p: Pick<OpsProfile, "device_count" | "is_default">): string | null {
  if (p.is_default) return "It is the default for new devices. Make another profile the default first.";
  if (p.device_count > 0) {
    return `${p.device_count} ${p.device_count === 1 ? "device uses" : "devices use"} it. Move them to another profile first.`;
  }
  return null;
}

const PROFILE_CODE_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/;

export function normalizeProfileCode(value: string): string {
  return value.trim().toLowerCase();
}

/** Null when the code is fine: lower-case letters, digits, - and _, up to 64. */
export function profileCodeError(value: string): string | null {
  const v = normalizeProfileCode(value);
  if (!v) return "Enter a code, e.g. essl-x2008.";
  return PROFILE_CODE_RE.test(v) ? null : "Use lower-case letters, digits, - or _ (no spaces), up to 64.";
}

export const COMMAND_LABELS: Record<string, string> = {
  check: "Check",
  info: "Info",
  reboot: "Restart",
  query_users: "Read users",
  push_user: "Send user",
  fetch_logs: "Fetch punches",
};

export function commandLabel(kind: string): string {
  return COMMAND_LABELS[kind] ?? kind;
}

export type Tone = "ok" | "warn" | "bad" | "muted";

export function commandStatusText(c: Pick<OpsDeviceCommand, "status" | "return_code" | "attempts">): string {
  switch (c.status) {
    case "queued":
      return "Waiting";
    case "sent":
      return c.attempts > 1 ? `Sent (${c.attempts} tries)` : "Sent";
    case "done":
      return "Done";
    case "failed":
      return c.return_code !== null ? `Failed (code ${c.return_code})` : "Failed";
    case "expired":
      return "Gave up (no answer)";
    default:
      return c.status;
  }
}

export function commandTone(status: CommandStatus): Tone {
  if (status === "done") return "ok";
  if (status === "queued" || status === "sent") return "warn";
  if (status === "failed") return "bad";
  return "muted";
}

/** Colour for an HTTP status in the request log. */
export function httpStatusTone(status: number): Tone {
  if (status >= 200 && status < 300) return "ok";
  if (status >= 400 && status < 500) return "warn";
  if (status >= 500) return "bad";
  return "muted";
}

/** "/iclock/cdata?SN=…&table=ATTLOG" — path plus its query string. */
export function requestTarget(row: Pick<DeviceRequestLogRow, "path" | "query">): string {
  const q = (row.query || "").replace(/^\?/, "");
  return q ? `${row.path}?${q}` : row.path;
}

/** Toast after queueing an ops command. */
export function opsCommandMessage(kind: OpsCommandKind, online: boolean): string {
  const when = online
    ? "It runs on the device's next check-in (within a minute or so)."
    : "The device is offline, so it runs when it connects again.";
  return `${commandLabel(kind)} queued. ${when}`;
}

/**
 * A time on the ops screens, in the operator's own time zone (devices belong to many shops;
 * the cached shop zone of some earlier admin sign-in would be wrong here).
 */
export function opsTime(iso: string | null | undefined, options?: Intl.DateTimeFormatOptions, fallback = "—"): string {
  return formatDateTime(iso, fallback, { timeZone: deviceTimeZone(), ...options });
}

/** "4 min ago" within a day, else the full time; "Never" when there is none. */
export function opsSeenText(iso: string | null | undefined, nowMs: number = Date.now()): string {
  if (!iso) return "Never";
  return agoText(iso, nowMs) ?? opsTime(iso);
}
