/**
 * Print jobs, stations, agents and cash drawer — contract: docs/v2/types/print-jobs.md.
 * Pure types + label helpers (no API client) so POS, Admin and tests can share them.
 */

export type PrintJobKind = "bill" | "kot" | "credit_note" | "z_report" | "drawer_kick" | "kot_move";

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

/** Printer reachability the agent reports (agent ≥ 0.6.0 checks it; older agents always say "online"). */
export type PrinterStatus = "online" | "offline" | "unknown";

export type PrintAgent = {
  id: string;
  agent_id: string;
  device_label: string;
  transport: string;
  os_name: string;
  agent_version: string;
  printer_status: PrinterStatus | (string & {});
  /** agent ≥ 0.6.0: printer_name, printer_error, printer_checked_at, app. */
  meta?: Record<string, unknown>;
  last_seen: string | null;
  last_poll_at: string | null;
  /** The print app is running (heartbeat or poll in the last 45 s). */
  is_online: boolean;
  /** `is_online && printer_status == "online"` — optional until every server sends it. */
  printer_online?: boolean;
  /** Why the printer is unreachable ("" when online / unknown) — optional until every server sends it. */
  printer_error?: string;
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
  /** Read-only for the shop; superadmin sets it (print-jobs.md § Copies). */
  print_copies?: PrintCopiesState;
  branches: BranchPrintSettings[];
};

export type CopyKind = "bill" | "kot" | "credit_note" | "z_report";

export type PrintCopies = Record<CopyKind, number>;

/** `print_copies` on settings + the ops endpoint. `custom` = superadmin saved them. */
export type PrintCopiesState = { copies: PrintCopies; custom: boolean };

export const COPY_KINDS: readonly { key: CopyKind; label: string; hint: string }[] = [
  { key: "bill", label: "Bill", hint: "2 = ORIGINAL FOR RECIPIENT + DUPLICATE FOR SUPPLIER. Reprints print once." },
  { key: "kot", label: "KOT", hint: "Also add-ons, cancellations and table moves." },
  { key: "credit_note", label: "Credit note", hint: "" },
  { key: "z_report", label: "Z report", hint: "Day close." },
];

export const MAX_COPIES = 3;

/** Agent version that prints the server's `copies` (older ones print once / their config). */
export const COPIES_AGENT_VERSION = "0.7.0";

/** "Bill 2 · KOT 1 · …" */
export function copiesSummary(copies: PrintCopies): string {
  return COPY_KINDS.map((k) => `${k.label} ${copies[k.key] ?? 1}`).join(" · ");
}

/** Running agents older than 0.7.0 ignore copies — say which, when any kind asks for more. */
export function copiesAgentWarning(
  agents: Pick<PrintAgent, "agent_id" | "agent_version" | "is_online">[],
  copies: PrintCopies | null | undefined,
): string | null {
  if (!copies || !COPY_KINDS.some((k) => (copies[k.key] ?? 1) > 1)) return null;
  const old = agents.filter((a) => a.is_online && !versionAtLeast(a.agent_version, COPIES_AGENT_VERSION));
  if (old.length === 0) return null;
  const names = old.map((a) => a.agent_id).join(", ");
  return `Update ${names} to print app ${COPIES_AGENT_VERSION}: older apps print one copy (KOTs: their own setting).`;
}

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
  kot_move: "KOT move",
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

/* ---- Printer + KOT print status (print-jobs.md § POS print status) ---- */

/** The agent's printer is reachable. Falls back for servers that predate `printer_online`. */
export function agentPrinterOnline(
  agent: Pick<PrintAgent, "is_online" | "printer_status" | "printer_online">,
): boolean {
  return agent.printer_online ?? (agent.is_online && agent.printer_status === "online");
}

/** Why the printer is unreachable: `printer_error`, else `meta.printer_error` (agent 0.6.0), else "". */
export function agentPrinterError(agent: Pick<PrintAgent, "printer_error" | "meta">): string {
  return (agent.printer_error ?? str(agent.meta?.printer_error)) || "";
}

/** "BlueTooth Printer" (agent 0.6.0 `meta.printer_name`), else the agent's device label / id. */
export function agentPrinterName(agent: Pick<PrintAgent, "agent_id" | "device_label" | "meta">): string {
  return str(agent.meta?.printer_name) || str(agent.device_label) || agent.agent_id;
}

/**
 * Admin → Printer agent row: "Printer online · BlueTooth Printer",
 * "Printer offline · BlueTooth Printer — Bluetooth link down", "Printer not checked yet",
 * "Print app not running".
 */
export function agentPrinterStatusText(
  agent: Pick<PrintAgent, "is_online" | "printer_status" | "printer_online" | "printer_error" | "meta">,
): string {
  if (!agent.is_online) return "Print app not running";
  const name = str(agent.meta?.printer_name);
  const named = name ? ` · ${name}` : "";
  if (agentPrinterOnline(agent)) return `Printer online${named}`;
  if (agent.printer_status === "offline") {
    const error = agentPrinterError(agent);
    return `Printer offline${named}${error ? ` — ${error}` : ""}`;
  }
  return "Printer not checked yet";
}

export type PrinterPillTone = "online" | "offline" | "app-offline" | "hidden";

export type PrinterPillState = {
  tone: PrinterPillTone;
  /** Short text shown on the pill (never colour alone). */
  label: string;
  /** Detail for the tooltip / expanded pill. */
  title: string;
};

const HIDDEN_PILL: PrinterPillState = { tone: "hidden", label: "", title: "" };

/**
 * POS / Admin printer pill (print-jobs.md § POS print status):
 * - hidden while loading (`null`) or when the shop has no agents;
 * - `app-offline` "Print app offline" when no agent `is_online` (stale rows of a retired
 *   computer are ignored while any agent is up);
 * - `offline` "Printer offline" when a running agent cannot reach its printer — even when
 *   another agent's printer is fine, because that station's KOTs would fail;
 * - `offline` "Printer not checked" when every running agent reports `unknown` (app just
 *   started, or no printer chosen in the app);
 * - `online` "Printer online" otherwise.
 */
export function printerPillState(
  agents:
    | Pick<
        PrintAgent,
        | "agent_id"
        | "device_label"
        | "is_online"
        | "printer_status"
        | "printer_online"
        | "printer_error"
        | "meta"
      >[]
    | null
    | undefined,
): PrinterPillState {
  if (!agents || agents.length === 0) return HIDDEN_PILL;
  const live = agents.filter((a) => a.is_online);
  if (live.length === 0) {
    const names = agents.map((a) => str(a.device_label) || a.agent_id).join(", ");
    return {
      tone: "app-offline",
      label: "Print app offline",
      title: `The MeelMate print app is not running on ${names}. Open it so KOTs and bills print.`,
    };
  }
  const many = live.length > 1;
  const down = live.filter((a) => !agentPrinterOnline(a) && a.printer_status === "offline");
  if (down.length > 0) {
    const why = down.map((a) => {
      const error = agentPrinterError(a) || "The print app cannot reach the printer.";
      return many ? `${agentPrinterName(a)}: ${error}` : error;
    });
    return { tone: "offline", label: "Printer offline", title: why.join(" · ") };
  }
  const up = live.filter((a) => agentPrinterOnline(a));
  if (up.length === 0) {
    return {
      tone: "offline",
      label: "Printer not checked",
      title:
        "The print app is running but has not reached the printer yet. If this stays, choose the printer in the print app.",
    };
  }
  return {
    tone: "online",
    label: "Printer online",
    title: `Ready: ${up.map((a) => agentPrinterName(a)).join(", ")}`,
  };
}

/** Jobs queued within this window of the newest KOT belong to the same send (one per station). */
export const KOT_BATCH_WINDOW_MS = 5000;

type KotJob = Pick<
  PrintJobRow,
  "id" | "kind" | "status" | "payload" | "order" | "error_message" | "queued_at" | "created_at" | "station_name"
>;

/**
 * When the job was made. `created_at` rather than `queued_at`: a manual retry resets
 * `queued_at`, which would split a retried station off its send.
 */
function jobMadeAt(job: Pick<PrintJobRow, "created_at" | "queued_at">): number {
  const t = Date.parse(job.created_at || job.queued_at || "");
  return Number.isNaN(t) ? 0 : t;
}

/**
 * The latest KOT send of an order: KOT jobs made within 5 s of the newest one, one per
 * station, sorted by station name. Cancelled jobs are hidden (after picking the batch, so an
 * all-cancelled latest send shows nothing rather than an older send). `orderId` drops other
 * orders' jobs in case the server ignores `?order=`.
 */
export function latestKotBatch<T extends KotJob>(jobs: readonly T[], orderId?: string): T[] {
  const kots = jobs.filter((j) => j.kind === "kot" && (!orderId || !j.order || j.order === orderId));
  if (kots.length === 0) return [];
  const newest = Math.max(...kots.map(jobMadeAt));
  return kots
    .filter((j) => newest - jobMadeAt(j) <= KOT_BATCH_WINDOW_MS && j.status !== "cancelled")
    .sort(
      (a, b) =>
        str(a.station_name).localeCompare(str(b.station_name)) || jobMadeAt(a) - jobMadeAt(b),
    );
}

/** A KOT of the batch is still on its way to the printer (keep polling). */
export function kotBatchActive(jobs: readonly Pick<PrintJobRow, "status">[]): boolean {
  return jobs.some((j) => j.status === "pending" || j.status === "printing");
}

export type KotChipStatus = "sent" | "printing" | "printed" | "failed";

export type KotChip = {
  /** "KOT 3 · Kitchen", "ADD-ON KOT 4 · Bar", "CANCEL KOT 5". */
  label: string;
  status: KotChipStatus;
  /** `error_message` of a failed job ("" otherwise). */
  error: string;
};

/** Text after the chip label: "Sent", "Printing", "Printed", "Not printed". */
export const KOT_CHIP_STATUS_TEXT: Record<KotChipStatus, string> = {
  sent: "Sent",
  printing: "Printing",
  printed: "Printed",
  failed: "Not printed",
};

const KOT_CHIP_STATUS: Record<string, KotChipStatus> = {
  pending: "sent",
  printing: "printing",
  printed: "printed",
  failed: "failed",
};

export function kotChip(job: Pick<PrintJobRow, "status" | "payload" | "error_message" | "station_name">): KotChip {
  const p = job.payload || {};
  const type = str(p.kot_type);
  const prefix = type === "addon" ? "ADD-ON " : type === "cancel" ? "CANCEL " : "";
  const seq = str(p.kot_seq);
  const station = str(job.station_name) || str(p.station_name);
  const status = KOT_CHIP_STATUS[job.status] || "sent";
  return {
    label: [`${prefix}KOT${seq ? ` ${seq}` : ""}`, station].filter(Boolean).join(" · "),
    status,
    error: status === "failed" ? str(job.error_message) : "",
  };
}
