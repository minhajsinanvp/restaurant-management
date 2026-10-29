/**
 * Menu cooking time (service-speed.md § 2 + § Superadmin cook times): set by MeelMate support in
 * Superadmin → shop → Cook times since 2026-10-29 (the shop's own Menu no longer changes it).
 * Pure helpers + the ops calls (one-tap switch, the item's minutes, the Excel sheet).
 */
import { api, apiDownload, apiUpload, ApiError, type DownloadedFile } from "./api";
import { opsApi } from "./opsShops";
import type { MenuItem } from "./types";

export const COOK_MINUTES_MAX = 180;

/** "" (blank = learn from sales) or a whole number 1–180; else the message to show. */
export function cookMinutesError(raw: string): string | null {
  const v = raw.trim();
  if (!v) return null;
  if (!/^\d+$/.test(v)) return "Whole minutes, e.g. 12";
  const n = Number(v);
  if (n < 1 || n > COOK_MINUTES_MAX) return `Between 1 and ${COOK_MINUTES_MAX} minutes`;
  return null;
}

/** The PATCH value: null for blank. Call only when `cookMinutesError` is null. */
export function cookMinutesValue(raw: string): number | null {
  const v = raw.trim();
  return v ? Number(v) : null;
}

/** "14", "14.4" — minutes as the server sent them (1 decimal at most, no trailing ".0"). */
function minutesText(n: number): string {
  return Number.isInteger(n) ? String(n) : n.toFixed(1).replace(/\.0$/, "");
}

/** Switch line: "~14 min (learned)", "12 min (set)", "Learns from sales", "No cooking time". */
export function cookTimeLabel(item: Pick<MenuItem, "cooking_time" | "normal_minutes" | "normal_source">): string {
  if (item.cooking_time === false) return "No cooking time";
  const n = item.normal_minutes;
  if (typeof n === "number" && n > 0) {
    const shown = minutesText(n);
    return item.normal_source === "learned" ? `~${shown} min (learned)` : `${shown} min (set)`;
  }
  return "Learns from sales";
}

export type SheetRowError = { row: number; message: string };
export type SheetResult = { ok: true; updated: number; unchanged: number } | { ok: false; errors: SheetRowError[]; message: string };

/** `[{row, message}]` from the error details (tolerates `{errors: [...]}` too). */
export function sheetErrors(details: unknown): SheetRowError[] {
  const list = Array.isArray(details)
    ? details
    : details && typeof details === "object" && Array.isArray((details as { errors?: unknown }).errors)
      ? (details as { errors: unknown[] }).errors
      : [];
  return list
    .filter((e): e is { row: unknown; message: unknown } => !!e && typeof e === "object")
    .map((e) => ({ row: Number(e.row) || 0, message: String(e.message ?? "") }))
    .filter((e) => e.message);
}

// ---------------------------------------------------------------------------
// Superadmin → shop → Cook times (`/ops/tenants/<id>/cook-times/`)
// ---------------------------------------------------------------------------

/** One active menu item on the Cook times tab (menu order). */
export type OpsCookTimeItem = {
  id: string;
  name: string;
  category_name: string;
  cooking_time: boolean;
  cook_minutes: number | null;
  normal_minutes: number | null;
  normal_source: "learned" | "set" | null;
  /** Learned median (≥ 5 kitchen-timed lines in 30 days); null = not learned yet. */
  learned_minutes: number | null;
  learned_lines: number;
};

export type OpsCookTimes = {
  /** The shop's Kitchen screen (`orders.kds`) switch: off → nothing is measured. */
  kitchen_screen: boolean;
  items: OpsCookTimeItem[];
};

export type OpsCookTimePatch = { cooking_time?: boolean; cook_minutes?: number | null };

/** "Learned 14 min (32 orders)" — null when the shop's own time isn't known yet. */
export function learnedLabel(item: Pick<OpsCookTimeItem, "learned_minutes" | "learned_lines">): string | null {
  const n = item.learned_minutes;
  if (typeof n !== "number" || !(n > 0)) return null;
  const orders = item.learned_lines;
  return `Learned ${minutesText(n)} min (${orders} order${orders === 1 ? "" : "s"})`;
}

/** Minutes box text for a saved value: "" (learn) or "12". */
export function cookMinutesInput(minutes: number | null | undefined): string {
  return typeof minutes === "number" && minutes > 0 ? String(minutes) : "";
}

function opsCookTimesPath(shopId: string): string {
  return `/ops/tenants/${encodeURIComponent(shopId)}/cook-times`;
}

export function loadOpsCookTimes(shopId: string): Promise<OpsCookTimes> {
  return api<OpsCookTimes>(`${opsCookTimesPath(shopId)}/`, opsApi);
}

/** Change one item (switch or minutes); the answer is that item's row. */
export function patchOpsCookTime(shopId: string, itemId: string, body: OpsCookTimePatch): Promise<OpsCookTimeItem> {
  return api<OpsCookTimeItem>(`${opsCookTimesPath(shopId)}/${encodeURIComponent(itemId)}/`, {
    method: "PATCH",
    ...opsApi,
    body,
  });
}

export function downloadOpsCookTimesSheet(shopId: string): Promise<DownloadedFile> {
  return apiDownload(`${opsCookTimesPath(shopId)}.xlsx`, {
    ...opsApi,
    headers: { Accept: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, */*" },
  });
}

/** Upload a filled sheet (.xlsx / .csv). All-or-nothing: row errors come back, nothing saved. */
export async function uploadOpsCookTimesSheet(shopId: string, file: File): Promise<SheetResult> {
  const formData = new FormData();
  formData.append("file", file);
  try {
    const res = await apiUpload<{ updated: number; unchanged: number }>(`${opsCookTimesPath(shopId)}/`, {
      ...opsApi,
      formData,
    });
    return { ok: true, updated: res.updated, unchanged: res.unchanged };
  } catch (err) {
    if (err instanceof ApiError && err.code === "sheet_errors") {
      return { ok: false, errors: sheetErrors(err.details), message: err.message };
    }
    throw err;
  }
}
