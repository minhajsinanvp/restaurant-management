/**
 * Superadmin → shop → Printers: print app logs and printer trouble
 * (print-jobs.md § Print app log + printer trouble, agent 1.2.6).
 */

import type { OpsPrintAgentsSummary, OpsPrinterTrouble } from "@/lib/admin/opsShops";

export type PrintAgentLogReason = "requested" | "restarted_after_freeze" | "crash";

/** `last_log` on an ops agent row. */
export type OpsAgentLastLog = {
  id: string;
  reason: PrintAgentLogReason | (string & {});
  created_at: string;
};

/** The log fields on `GET /ops/tenants/<id>/print-agents/` rows (the rest is `PrintAgent`). */
export type OpsAgentLogFields = {
  id: string;
  agent_id: string;
  log_requested_at?: string | null;
  last_log?: OpsAgentLastLog | null;
  failed_30m?: number;
};

/** `GET …/print-agents/<agent_pk>/logs/` row (no text). */
export type OpsAgentLogRow = {
  id: string;
  reason: PrintAgentLogReason | (string & {});
  created_at: string;
  agent_version: string;
  computer: string;
  size: number;
};

/** `GET …/print-agents/<agent_pk>/logs/<log_id>/`. */
export type OpsAgentLogText = OpsAgentLogRow & { text: string };

/** Poll the agents list this often after Get log … */
export const LOG_POLL_MS = 5_000;
/** … for at most this long. */
export const LOG_WAIT_MS = 120_000;

const REASON_LABELS: Record<PrintAgentLogReason, string> = {
  requested: "You asked",
  restarted_after_freeze: "Restarted after a freeze",
  crash: "Crashed",
};

/** Why the print app sent this log, in plain words. */
export function printLogReasonLabel(reason: string | null | undefined): string {
  return REASON_LABELS[reason as PrintAgentLogReason] ?? "Log";
}

/** "812 B", "14 KB", "1.2 MB" for a log's `size`. */
export function formatLogSize(size: number | null | undefined): string {
  const n = Math.max(0, Math.round(Number(size) || 0));
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/**
 * The red printer-trouble line for a shop card and the Printers banner, or null when the
 * shop's printing looks fine. No "⚠": the page draws the warning icon itself.
 */
export function opsPrinterTroubleLine(
  summary: Pick<OpsPrintAgentsSummary, "trouble"> | null | undefined,
): string | null {
  const trouble: OpsPrinterTrouble | null | undefined = summary?.trouble;
  if (!trouble) return null;
  const failed = Math.max(0, trouble.failed_30m || 0);
  const notPrinted = failed > 0 ? `${plural(failed, "bill")} not printed in 30 min` : "";
  if (trouble.kind === "app_restarted") {
    const restarted = "Print app restarted after a freeze today";
    return notPrinted ? `${restarted} · ${notPrinted}` : restarted;
  }
  if (trouble.kind === "app_silent") {
    return `${notPrinted || "Bills not printed"} · print app not answering`;
  }
  const error = (trouble.last_error || "").trim();
  return `${notPrinted || "Bills not printed"} · ${error ? `printer: ${error}` : "printer not printing"}`;
}

/**
 * Get log button state for one printer:
 * - `idle`: nothing asked (or the log came);
 * - `waiting`: asked and we are still polling (inside the 2 min window);
 * - `asked`: asked, the window is over, the app sends it when it next runs.
 */
export type LogAskState = "idle" | "waiting" | "asked";

export function logAskState(
  logRequestedAt: string | null | undefined,
  waitUntilMs: number | undefined,
  nowMs: number,
): LogAskState {
  if (!logRequestedAt) return "idle";
  if (waitUntilMs != null && nowMs < waitUntilMs) return "waiting";
  // Opened the page while a fresh ask is still pending: keep waiting until 2 min after it.
  const askedMs = Date.parse(logRequestedAt);
  if (Number.isFinite(askedMs) && nowMs - askedMs < LOG_WAIT_MS) return "waiting";
  return "asked";
}

/** Shop-local "YYYY-MM-DD-HHMM" (24 h) for a log file name. */
function stampForFile(iso: string, timeZone?: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "log";
  let parts: Intl.DateTimeFormatPart[];
  try {
    parts = new Intl.DateTimeFormat("en-GB", {
      timeZone: timeZone || undefined,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).formatToParts(date);
  } catch {
    return date.toISOString().slice(0, 16).replace("T", "-").replace(":", "");
  }
  const get = (type: Intl.DateTimeFormatPartTypes) => parts.find((p) => p.type === type)?.value || "00";
  return `${get("year")}-${get("month")}-${get("day")}-${get("hour")}${get("minute")}`;
}

/** Keep a file name to letters, digits, dot, dash and underscore. */
function fileSafe(text: string): string {
  return text.trim().replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "") || "printer";
}

/** `<shop-slug>-<agent_id>-<yyyy-mm-dd-hhmm>.txt`, the time in the shop's timezone. */
export function printLogFileName(
  shopSlug: string,
  agentId: string,
  createdAt: string,
  timeZone?: string,
): string {
  return `${fileSafe(shopSlug)}-${fileSafe(agentId)}-${stampForFile(createdAt, timeZone)}.txt`;
}

/** Save the log text as a .txt file (built in the browser, nothing is fetched again). */
export function downloadPrintLog(fileName: string, text: string): void {
  const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fileName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
}
