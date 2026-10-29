/**
 * Menu cooking time (service-speed.md § 2): the one-tap switch, the item's minutes and the
 * Excel sheet (download → fill in → upload). Pure helpers + the calls.
 */
import { api, apiDownload, apiUpload, ApiError } from "./api";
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

/** Card line: "~14 min (learned)", "12 min (set)", "Learns from sales", "No cooking time". */
export function cookTimeLabel(item: Pick<MenuItem, "cooking_time" | "normal_minutes" | "normal_source">): string {
  if (item.cooking_time === false) return "No cooking time";
  const n = item.normal_minutes;
  if (typeof n === "number" && n > 0) {
    const shown = Number.isInteger(n) ? String(n) : n.toFixed(1).replace(/\.0$/, "");
    return item.normal_source === "learned" ? `~${shown} min (learned)` : `${shown} min (set)`;
  }
  return "Learns from sales";
}

export function setCookingTime(itemId: string, on: boolean): Promise<MenuItem> {
  return api<MenuItem>(`/catalog/items/${itemId}/`, { method: "PATCH", body: { cooking_time: on } });
}

export async function downloadCookTimesSheet() {
  return apiDownload("/catalog/items/cook-times.xlsx", {
    headers: { Accept: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, */*" },
  });
}

export type SheetRowError = { row: number; message: string };
export type SheetResult = { ok: true; updated: number; unchanged: number } | { ok: false; errors: SheetRowError[]; message: string };

/** Upload a filled sheet (.xlsx / .csv). All-or-nothing: row errors come back, nothing saved. */
export async function uploadCookTimesSheet(file: File): Promise<SheetResult> {
  const formData = new FormData();
  formData.append("file", file);
  try {
    const res = await apiUpload<{ updated: number; unchanged: number }>("/catalog/items/cook-times/", { formData });
    return { ok: true, updated: res.updated, unchanged: res.unchanged };
  } catch (err) {
    if (err instanceof ApiError && err.code === "sheet_errors") {
      return { ok: false, errors: sheetErrors(err.details), message: err.message };
    }
    throw err;
  }
}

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
