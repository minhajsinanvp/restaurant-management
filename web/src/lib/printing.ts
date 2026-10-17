/**
 * Print jobs, stations, agents and cash drawer — contract: docs/v2/types/print-jobs.md.
 * Pure types + label helpers (no API client) so POS, Admin and tests can share them.
 */

export type PrintJobKind = "bill" | "kot" | "credit_note" | "z_report" | "drawer_kick";

export type PrintJobRow = {
  id: string;
  kind: PrintJobKind | string;
  status: string;
  payload: Record<string, unknown>;
  invoice: string | null;
  order: string | null;
  error_message: string;
  device_label: string;
  printed_at: string | null;
  queued_at: string;
  created_at: string;
  station: string | null;
  station_code: string;
  station_name: string;
  claimed_at: string | null;
  claimed_by: string;
};

export type PrintStation = {
  id: string;
  branch_id: string;
  branch_name: string;
  code: string;
  name: string;
  is_default_kitchen: boolean;
  is_receipt: boolean;
  sort_order: number;
  agent_ids: string[];
};

export type PrintStationRef = Pick<PrintStation, "id" | "code" | "name" | "branch_id">;

export type PrintAgent = {
  id: string;
  agent_id: string;
  device_label: string;
  transport: string;
  os_name: string;
  agent_version: string;
  printer_status: string;
  last_seen: string | null;
  last_poll_at: string | null;
  is_online: boolean;
  station_ids: string[];
  stations: PrintStationRef[];
  declared_stations: string[];
  branch_code: string;
  routing: "stations" | "all";
};

export type BranchPrintSettings = {
  branch_id: string;
  branch_name: string;
  branch_code: string;
  is_default: boolean;
  cash_drawer_enabled: boolean;
  drawer_pin: 0 | 1;
};

export type PrintSettings = {
  print_job_timeout_seconds: number;
  print_bill_on_close: boolean;
  print_kot_on_send: boolean;
  branches: BranchPrintSettings[];
};

/** Agent version that understands stations + drawer kicks. */
export const STATION_AGENT_VERSION = "0.4.0";

/** Agent version that prints KOT `modifiers` ("  + Extra cheese"); older agents drop them. */
export const MODIFIER_AGENT_VERSION = "0.5.0";

const KIND_LABELS: Record<string, string> = {
  bill: "Bill",
  kot: "KOT",
  credit_note: "Credit note",
  z_report: "Z report",
  drawer_kick: "Drawer kick",
};

export function printJobKindLabel(kind: string): string {
  return KIND_LABELS[kind] || kind.replace(/_/g, " ");
}

function str(value: unknown): string {
  return typeof value === "string" ? value.trim() : typeof value === "number" ? String(value) : "";
}

/**
 * Human label for a job row: "KOT · Bar · ORD-12 · T4", "ADD-ON KOT · Kitchen · ORD-12",
 * "Bill MM/26-27/0042 (duplicate)", "Credit note CN/26-27/0003", "Z report #3",
 * "Drawer kick · no sale".
 */
export function printJobLabel(job: Pick<PrintJobRow, "id" | "kind" | "payload" | "station_name">): string {
  const p = job.payload || {};
  const station = str(job.station_name) || str(p.station_name);
  const table = str(p.table_label);
  const parts: string[] = [];
  switch (job.kind) {
    case "kot": {
      const type = str(p.kot_type);
      parts.push(type === "addon" ? "ADD-ON KOT" : type === "cancel" ? "Cancel KOT" : "KOT");
      if (station) parts.push(station);
      if (str(p.order_number)) parts.push(str(p.order_number));
      if (table) parts.push(table);
      break;
    }
    case "bill": {
      const number = str(p.invoice_number);
      parts.push(number ? `Bill ${number}` : "Bill");
      if (table) parts.push(table);
      if (p.is_duplicate === true) parts[0] += " (duplicate)";
      break;
    }
    case "credit_note": {
      const number = str(p.credit_note_number) || str(p.number);
      parts.push(number ? `Credit note ${number}` : "Credit note");
      if (str(p.original_invoice_number)) parts.push(`against ${str(p.original_invoice_number)}`);
      if (p.is_duplicate === true) parts[0] += " (duplicate)";
      break;
    }
    case "z_report": {
      const prefix = str(p.kind) === "x" ? "X report" : "Z report";
      parts.push(str(p.number) ? `${prefix} #${str(p.number)}` : prefix);
      if (str(p.business_date)) parts.push(str(p.business_date));
      break;
    }
    case "drawer_kick": {
      parts.push("Drawer kick");
      if (str(p.reason) === "no_sale") parts.push("no sale");
      else if (str(p.invoice_number)) parts.push(`cash ${str(p.invoice_number)}`);
      else parts.push("cash payment");
      break;
    }
    default:
      parts.push(printJobKindLabel(String(job.kind || "job")));
      parts.push(job.id.slice(0, 8));
  }
  if (job.kind !== "kot" && station) parts.push(station);
  return parts.join(" · ");
}

/** "0.3.1" < "0.4.0" — tolerant of blanks / suffixes. */
export function versionAtLeast(version: string, min: string): boolean {
  const nums = (v: string) => (v.match(/\d+/g) || []).slice(0, 3).map(Number);
  const a = nums(version || "");
  const b = nums(min);
  if (!a.length) return false;
  for (let i = 0; i < 3; i += 1) {
    const x = a[i] ?? 0;
    const y = b[i] ?? 0;
    if (x !== y) return x > y;
  }
  return true;
}

/** One option per station code (categories route by code, resolved per branch). */
export function stationCodeOptions(stations: PrintStation[]): { code: string; name: string }[] {
  const seen = new Map<string, string>();
  for (const s of [...stations].sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name))) {
    if (!seen.has(s.code)) seen.set(s.code, s.name);
  }
  return [...seen.entries()].map(([code, name]) => ({ code, name }));
}

/**
 * Routing warnings for Admin → Printer (print-jobs.md § Routing (poll)): unrouted jobs only
 * reach agents without stations, so tell the owner when none exists.
 */
export function routingWarnings(stations: PrintStation[], agents: PrintAgent[]): string[] {
  if (stations.length === 0) return [];
  const out: string[] = [];
  const catchAll = agents.some((a) => a.routing === "all");
  const branches = new Map<string, PrintStation[]>();
  for (const s of stations) branches.set(s.branch_id, [...(branches.get(s.branch_id) || []), s]);
  const multi = branches.size > 1;
  for (const list of branches.values()) {
    const where = multi ? ` in ${list[0].branch_name}` : "";
    if (!catchAll && !list.some((s) => s.is_receipt)) {
      out.push(
        `No receipt station${where}: bills, credit notes, Z reports and drawer kicks only print on an agent without stations, and every agent has stations.`,
      );
    }
    if (!catchAll && !list.some((s) => s.is_default_kitchen)) {
      out.push(
        `No default kitchen station${where}: items whose category has no station only print on an agent without stations.`,
      );
    }
  }
  const served = new Set(agents.flatMap((a) => a.stations.map((s) => s.id)));
  const idle = stations.filter((s) => !served.has(s.id));
  if (idle.length && !catchAll) {
    out.push(`No agent prints ${idle.map((s) => s.name).join(", ")} — assign one below.`);
  }
  return out;
}

/**
 * Admin → Printer: agents whose last heartbeat reports a version below 0.5.0 silently drop
 * modifiers from KOTs (modifiers.md § Kitchen). Only matters once the shop has live modifier
 * groups. Returns null when there is nothing to warn about.
 */
export function modifierAgentWarning(
  agents: Pick<PrintAgent, "agent_id" | "agent_version">[],
  liveModifierGroups: number,
): string | null {
  if (liveModifierGroups <= 0) return null;
  const old = agents.filter((a) => !versionAtLeast(a.agent_version, MODIFIER_AGENT_VERSION));
  if (old.length === 0) return null;
  const names = old
    .map((a) => (a.agent_version ? `${a.agent_id} (v${a.agent_version})` : `${a.agent_id} (version unknown)`))
    .join(", ");
  return `Modifiers won't print on KOTs from ${names} until the agent is updated to ${MODIFIER_AGENT_VERSION}. The kitchen would miss choices like spice level and add-ons.`;
}
