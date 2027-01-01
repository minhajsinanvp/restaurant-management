/**
 * Kitchen slips that need a person (print-jobs.md § Failed slip alert, § Reprint): pure helpers
 * for the POS alert and the ticket's "Kitchen slips" sheet.
 */
import { kotChip, type PrintJobRow } from "@/lib/printing";

const KITCHEN_KINDS = new Set(["kot", "kot_move"]);

/** Failed slips from the `meta` of GET /print-jobs/agents/ (an older server sends none → []). */
export function failedSlips(meta: Record<string, unknown>): PrintJobRow[] {
  return Array.isArray(meta.failed_slips) ? (meta.failed_slips as PrintJobRow[]) : [];
}

const str = (v: unknown) => (typeof v === "string" || typeof v === "number" ? String(v).trim() : "");

/** "Table T3", "TOKEN 5" or "Takeaway". */
export function slipPlace(job: Pick<PrintJobRow, "payload">): string {
  const p = job.payload || {};
  const token = str(p.token_label) || (str(p.token_number) ? `Token ${str(p.token_number)}` : "");
  if (token) return token;
  const table = str(p.table_label) || str(p.to_table);
  if (!table || table.toLowerCase() === "takeaway") return "Takeaway";
  return /^table\b/i.test(table) ? table : `Table ${table}`;
}

/** "2 × Chicken Biriyani, 1 × Tea"; a cancel slip says "Cancel 1 × Tea". */
export function slipItems(job: Pick<PrintJobRow, "payload">, max = 4): string {
  const p = job.payload || {};
  const rows = Array.isArray(p.lines) ? (p.lines as Record<string, unknown>[]) : [];
  const names = rows.map((r) => `${str(r.quantity) || "1"} × ${str(r.name)}`);
  const text = names.length > max ? `${names.slice(0, max).join(", ")} + ${names.length - max} more` : names.join(", ");
  return str(p.kot_type) === "cancel" ? `Cancel ${text}` : text;
}

/** "KOT 2 · Kitchen 1", "TABLE MOVE · Kitchen 1". */
export function slipLabel(job: PrintJobRow): string {
  if (job.kind !== "kot_move") return kotChip(job).label;
  const station = str(job.station_name) || str(job.payload?.station_name);
  return ["Table move", station].filter(Boolean).join(" · ");
}

/** One order's kitchen slips, newest first, cancelled jobs left out. */
export function kitchenSlips(rows: readonly PrintJobRow[], orderId: string): PrintJobRow[] {
  return rows
    .filter((j) => KITCHEN_KINDS.has(j.kind) && j.order === orderId && j.status !== "cancelled")
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
}

/**
 * Failed slips to shout about: not put away on this device. The key has `queued_at`, so a slip
 * tried again that fails again shouts again.
 */
export function slipKey(job: Pick<PrintJobRow, "id" | "queued_at">): string {
  return `${job.id}|${job.queued_at}`;
}

export function slipsToShow(failed: readonly PrintJobRow[], told: ReadonlySet<string>): PrintJobRow[] {
  return failed.filter((j) => !told.has(slipKey(j)));
}

const TOLD_KEY = "meelmate.pos.kitchen_told";

export function readTold(): Set<string> {
  try {
    const raw = JSON.parse(window.sessionStorage.getItem(TOLD_KEY) || "[]") as unknown;
    return new Set(Array.isArray(raw) ? raw.filter((v): v is string => typeof v === "string") : []);
  } catch {
    return new Set();
  }
}

export function saveTold(told: ReadonlySet<string>): void {
  try {
    window.sessionStorage.setItem(TOLD_KEY, JSON.stringify([...told].slice(-50)));
  } catch {
    /* private mode: put away until the next page load only */
  }
}
