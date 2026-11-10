/**
 * Printer setup checklist + 1.2.7 extras (print-jobs.md § Printer setup checklist + 1.2.7
 * extras, agent 1.2.7). Shared by POS (pill), Admin → Printer and Superadmin → shop → Printers.
 */

import { formatTime, todayYmd } from "@/lib/datetime";
import type { PrinterConnection } from "@/lib/printPaper";

export type SetupStepState = "done" | "todo" | "na";

export type SetupStep = { key: string; label: string; state: SetupStepState; hint: string };

/** `setup` on agent rows, map rows and the heartbeat response. */
export type PrinterSetup = {
  all_set: boolean;
  done: number;
  total: number;
  steps: SetupStep[];
};

export type SelfCheck = { at: string; ok: boolean; problems: string[] };

export type BackupRoute = { transport: "network"; host: string; port: number };

/** `backup_job` on a bill print job whose copy went to the backup printer (§ 4. Backup printer). */
export type BackupJobRef = { id: string; status: string; agent_name: string };

/* ---- Setup checklist ---- */

/** Steps still to do (na counts as done). */
export function setupTodoCount(setup: PrinterSetup | null | undefined): number {
  return (setup?.steps || []).filter((s) => s.state === "todo").length;
}

/** Card top: "All set", or "Setup 6 of 9 · 1 to do". Null when the server sends no setup. */
export function setupHeadline(setup: PrinterSetup | null | undefined): {
  text: string;
  allSet: boolean;
  pct: number;
} | null {
  if (!setup) return null;
  const todo = setupTodoCount(setup);
  const allSet = setup.all_set || todo === 0;
  const total = Math.max(0, setup.total);
  const done = Math.max(0, Math.min(setup.done, total));
  const pct = total ? Math.round((done / total) * 100) : 100;
  if (allSet) return { text: "All set", allSet: true, pct: 100 };
  return { text: `Setup ${done} of ${total} · ${todo} to do`, allSet: false, pct };
}

export const SETUP_STATE_LABELS: Record<SetupStepState, string> = {
  done: "Done",
  todo: "To do",
  na: "Not on this printer",
};

/**
 * Shop card chip from all its printers: "Printers: all set" / "Printers: 2 to do".
 * Null when no printer row has a setup (older server or no print app).
 */
export function shopSetupChip(todoCounts: readonly (number | null | undefined)[]): {
  text: string;
  allSet: boolean;
} | null {
  const known = todoCounts.filter((n): n is number => typeof n === "number");
  if (!known.length) return null;
  const todo = known.reduce((a, b) => a + Math.max(0, b), 0);
  return todo === 0 ? { text: "Printers: all set", allSet: true } : { text: `Printers: ${todo} to do`, allSet: false };
}

/* ---- WiFi backup route ---- */

export const DEFAULT_RAW_PORT = 9100;

/** "192.168.1.50:9100" for a select value; "" = none. */
export function routeKey(route: Pick<BackupRoute, "host" | "port"> | null | undefined): string {
  if (!route || !route.host) return "";
  return `${route.host}:${route.port || DEFAULT_RAW_PORT}`;
}

/** "192.168.1.50:9100" → route; "" or junk → null. */
export function routeFromKey(key: string): BackupRoute | null {
  const m = /^(.+?)(?::(\d{1,5}))?$/.exec(key.trim());
  if (!key.trim() || !m) return null;
  const port = m[2] ? Number(m[2]) : DEFAULT_RAW_PORT;
  return { transport: "network", host: m[1], port: port > 0 && port < 65536 ? port : DEFAULT_RAW_PORT };
}

/** Network routes the printer check found (plus the saved one, so it never vanishes). */
export function backupRouteOptions(
  connections: readonly PrinterConnection[] | null | undefined,
  saved: BackupRoute | null | undefined,
): { key: string; label: string }[] {
  const out: { key: string; label: string }[] = [];
  for (const c of connections || []) {
    if ((c.transport || "").toLowerCase() !== "network") continue;
    const route = routeFromKey(c.address || "");
    if (!route) continue;
    const key = routeKey(route);
    if (out.some((o) => o.key === key)) continue;
    const label = (c.label || "").trim() || "Network";
    out.push({ key, label: label.includes(route.host) ? label : `${label} ${route.host}` });
  }
  const savedKey = routeKey(saved);
  if (savedKey && !out.some((o) => o.key === savedKey)) {
    out.push({ key: savedKey, label: `${saved!.host} (saved)` });
  }
  return out;
}

/* ---- Morning self-check + printer warning ---- */

const DAY_MS = 24 * 60 * 60 * 1000;

/**
 * "Today 9:02 am · OK" / "Today 9:02 am · Paper low, Cover open" / "10 Nov, 9:02 am · OK".
 * `tone` warn when problems were found.
 */
export function selfCheckText(
  check: SelfCheck | null | undefined,
  timeZone?: string,
  now: Date = new Date(),
): { text: string; tone: "ok" | "warn" } | null {
  if (!check || !check.at) return null;
  const at = new Date(check.at);
  if (Number.isNaN(at.getTime())) return null;
  const tz = timeZone || undefined;
  const sameDay = todayYmd(tz, at) === todayYmd(tz, now);
  const time = formatTime(check.at, "", tz ? { timeZone: tz } : undefined);
  const when = sameDay
    ? `Today ${time}`
    : at.toLocaleDateString(undefined, { day: "numeric", month: "short", ...(tz ? { timeZone: tz } : {}) }) + `, ${time}`;
  const problems = (check.problems || []).filter(Boolean);
  if (check.ok && !problems.length) return { text: `${when} · OK`, tone: "ok" };
  return { text: `${when} · ${problems.length ? problems.join(", ") : "Problem found"}`, tone: "warn" };
}

type NoticeAgent = {
  id: string;
  agent_id: string;
  device_label?: string;
  is_online: boolean;
  routing?: string;
  prints_nothing?: boolean;
  printer_warning?: string;
  self_check?: SelfCheck | null;
};

export type PrinterNotice = { text: string; agentPk: string; name: string; kind: "warning" | "self_check" };

/**
 * POS pill: a live printer's own warning ("Cover open") first, then a failed self-check from the
 * last 24 h ("Printer check: WiFi backup not reachable"). Null when none.
 */
export function posPrinterNotice(
  agents: readonly NoticeAgent[] | null | undefined,
  now: number = Date.now(),
): PrinterNotice | null {
  const live = (agents || []).filter((a) => a.is_online && !a.prints_nothing && a.routing !== "none");
  const name = (a: NoticeAgent) => (a.device_label || "").trim() || a.agent_id;
  for (const a of live) {
    const warning = (a.printer_warning || "").trim();
    if (warning) return { text: warning, agentPk: a.id, name: name(a), kind: "warning" };
  }
  for (const a of live) {
    const c = a.self_check;
    if (!c || c.ok || !c.at) continue;
    const age = now - Date.parse(c.at);
    if (!(age >= 0 && age < DAY_MS)) continue;
    const problems = (c.problems || []).filter(Boolean);
    return {
      text: problems.length ? `Printer check: ${problems[0]}` : "Printer check: problem",
      agentPk: a.id,
      name: name(a),
      kind: "self_check",
    };
  }
  return null;
}

/* ---- Paper use report (§ 5) ---- */

export type PaperUseDay = { date: string; slips: number; bills: number; metres: number };
export type PaperUseRow = { agent_id: string; name: string; days: PaperUseDay[]; rolls_used: number };

/** "1.2 m", "0.4 m". */
export function formatMetres(m: number | null | undefined): string {
  const n = Math.max(0, Number(m) || 0);
  return `${n < 10 ? n.toFixed(1) : Math.round(n)} m`;
}

/** "≈ 1.4 rolls a week" from the rolls used over `days` days; "" when none. */
export function rollsPerWeekText(rollsUsed: number | null | undefined, days: number): string {
  const r = Number(rollsUsed) || 0;
  if (r <= 0 || days <= 0) return "";
  const perWeek = (r * 7) / days;
  const shown = perWeek < 10 ? Math.round(perWeek * 10) / 10 : Math.round(perWeek);
  return `≈ ${shown} roll${shown === 1 ? "" : "s"} a week`;
}

/* ---- Shop logo on bill (§ 7) ---- */

export const BILL_LOGO_MAX_BYTES = 300 * 1024;
const BILL_LOGO_TYPES = new Set(["image/png", "image/jpeg"]);

/** Checked before upload: PNG / JPEG, ≤ 300 KB. Null when fine. */
export function billLogoFileError(file: Pick<File, "type" | "size" | "name">): string | null {
  const type = (file.type || "").toLowerCase();
  const byName = /\.(png|jpe?g)$/i.test(file.name || "");
  if (!BILL_LOGO_TYPES.has(type) && !(type === "" && byName)) return "Pick a PNG or JPEG picture.";
  if (file.size > BILL_LOGO_MAX_BYTES) {
    return `This picture is ${Math.ceil(file.size / 1024)} KB. The logo can be up to 300 KB.`;
  }
  return null;
}
