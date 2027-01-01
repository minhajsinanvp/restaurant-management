/**
 * Print jobs, stations, agents and cash drawer — contract: docs/v2/types/print-jobs.md.
 * Pure types + label helpers (no API client) so POS, Admin and tests can share them.
 */

import {
  parseRollLength,
  parseWarnBills,
  PAPER_LOW_BILLS_DEFAULT,
  rollLengthText,
  type PaperState,
  type PrinterCapabilities,
} from "@/lib/printPaper";
import {
  routeFromKey,
  routeKey,
  type BackupJobRef,
  type BackupRoute,
  type PrinterSetup,
  type SelfCheck,
} from "@/lib/printSetup";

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
  /** The copy on the backup printer when this bill failed (§ 4. Backup printer); optional. */
  backup_job?: BackupJobRef | null;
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
  /** Supplier printer's own station: a copy of every KOT (§ Supplier printer, 2026-11-02). */
  is_supplier?: boolean;
  sort_order: number;
  agent_ids: string[];
};

/**
 * A station on `PrintAgent.stations`. `is_receipt` / `is_default_kitchen` (2026-10-18, § Printer
 * map) say which tick it stands for — optional until every server sends them.
 */
export type PrintStationRef = Pick<PrintStation, "id" | "code" | "name" | "branch_id"> &
  Partial<Pick<PrintStation, "is_receipt" | "is_default_kitchen" | "is_supplier">>;

/**
 * `stations` = has stations (ticked in the printer map or declared by the app);
 * `all` = never set up (prints everything no other printer takes);
 * `none` = superadmin ticked nothing (`prints_nothing`).
 */
export type PrintAgentRouting = "stations" | "all" | "none";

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
  routing: PrintAgentRouting;
  /** Superadmin left every tick off (print-jobs.md § Printer map) — optional until every server sends it. */
  prints_nothing?: boolean;
  /** Paper low (print-jobs.md § Paper low + printer check); null = warning off. Optional for older servers. */
  paper?: PaperState | null;
  /** "Cover open" / "Paper out" from the printer (§ 1.2.7 extras, 2); "" when fine. */
  printer_warning?: string;
  /** Last morning self-check (§ 3). */
  self_check?: SelfCheck | null;
  /** Setup checklist (§ Printer setup checklist). */
  setup?: PrinterSetup | null;
};

export type BranchPrintSettings = {
  branch_id: string;
  branch_name: string;
  branch_code: string;
  is_default: boolean;
  cash_drawer_enabled: boolean;
  drawer_pin: 0 | 1;
  /** This branch's routing comes from the superadmin printer map (set by its first save). */
  routing_managed?: boolean;
};

export type PrintSettings = {
  print_job_timeout_seconds: number;
  print_bill_on_close: boolean;
  print_kot_on_send: boolean;
  /** Read-only for the shop; superadmin sets it (print-jobs.md § Copies). */
  print_copies?: PrintCopiesState;
  branches: BranchPrintSettings[];
  /** Kitchens without a printer (§ Section without a printer); missing on an older server. */
  kot_gaps?: KotGap[];
};

/** `prints_on` = the main kitchen that takes the slips, "" when nothing prints them. */
export type KotGap = { section: string; prints_on: string };

/** Admin → Printer warning for a kitchen without a printer. */
export function kotGapText(gap: KotGap): string {
  return gap.prints_on
    ? `${gap.section} has no printer, so its dishes print on ${gap.prints_on}.`
    : `${gap.section} has no printer: its dishes print no kitchen slip. Ask MeelMate support to set one, unless that kitchen only uses the kitchen screen.`;
}

export type CopyKind = "bill" | "kot" | "credit_note" | "z_report" | "pre_bill";

export type PrintCopies = Record<CopyKind, number>;

/** `print_copies` on settings + the ops endpoint. `custom` = superadmin saved them. */
export type PrintCopiesState = { copies: PrintCopies; custom: boolean };

export const COPY_KINDS: readonly { key: CopyKind; label: string; hint: string }[] = [
  { key: "bill", label: "Bill", hint: "2 = ORIGINAL FOR RECIPIENT + DUPLICATE FOR SUPPLIER. Reprints print once." },
  { key: "kot", label: "KOT", hint: "Also add-ons, cancellations and table moves." },
  { key: "credit_note", label: "Credit note", hint: "" },
  { key: "z_report", label: "Z report", hint: "Day close." },
  {
    key: "pre_bill",
    label: "Print bill (pay later)",
    hint: "Identical slips when staff tap Print bill before payment. Works with every print app version.",
  },
];

/** Kinds sent as the payload's `copies` (need print app 0.7.0+); pre-bill copies are separate jobs. */
const AGENT_COPY_KINDS: readonly CopyKind[] = ["bill", "kot", "credit_note", "z_report"];

export const MAX_COPIES = 3;

/** Agent version that prints the server's `copies` (older ones print once / their config). */
export const COPIES_AGENT_VERSION = "0.7.0";

/** "Bill 2 · KOT 1 · …" */
export function copiesSummary(copies: PrintCopies): string {
  return COPY_KINDS.map((k) => `${k.label} ${copies[k.key] ?? 1}`).join(" · ");
}

/** Printer-map rows say `mode`, agent rows say `routing`; either way a spare prints nothing. */
type MaybePrintsNothing = { routing?: string; mode?: string };

/** False for a printer superadmin set to print nothing — version warnings skip it. */
function printsSomething(a: MaybePrintsNothing): boolean {
  return a.routing !== "none" && a.mode !== "nothing";
}

/** Running agents older than 0.7.0 ignore copies — say which, when any kind asks for more. */
export function copiesAgentWarning(
  agents: (Pick<PrintAgent, "agent_id" | "agent_version" | "is_online"> & MaybePrintsNothing)[],
  copies: PrintCopies | null | undefined,
): string | null {
  if (!copies || !AGENT_COPY_KINDS.some((k) => (copies[k] ?? 1) > 1)) return null;
  const old = agents.filter(
    (a) => a.is_online && printsSomething(a) && !versionAtLeast(a.agent_version, COPIES_AGENT_VERSION),
  );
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

/**
 * Admin → Printer: agents whose last heartbeat reports a version below 0.5.0 silently drop
 * modifiers from KOTs (modifiers.md § Kitchen). Only matters once the shop has live modifier
 * groups. Returns null when there is nothing to warn about.
 */
export function modifierAgentWarning(
  agents: (Pick<PrintAgent, "agent_id" | "agent_version"> & MaybePrintsNothing)[],
  liveModifierGroups: number,
): string | null {
  if (liveModifierGroups <= 0) return null;
  const old = agents.filter(
    (a) => printsSomething(a) && !versionAtLeast(a.agent_version, MODIFIER_AGENT_VERSION),
  );
  if (old.length === 0) return null;
  const names = old
    .map((a) => (a.agent_version ? `${a.agent_id} (v${a.agent_version})` : `${a.agent_id} (version unknown)`))
    .join(", ");
  return `Modifiers won't print on KOTs from ${names} until the print app is updated to ${MODIFIER_AGENT_VERSION}. The kitchen would miss choices like spice level and add-ons.`;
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

/** Printer pill refresh (print-jobs.md § POS print status): every 15 s, every 3 s while it is
 *  amber. The print app (1.2.2) re-checks an offline printer every 3 s, so a printer switched
 *  back on turns the pill green within ~6 s instead of up to 45 s. */
export const PRINTER_PILL_POLL_MS = 15_000;
export const PRINTER_PILL_OFFLINE_POLL_MS = 3_000;

export function printerPillPollMs(tone: PrinterPillTone): number {
  return tone === "offline" ? PRINTER_PILL_OFFLINE_POLL_MS : PRINTER_PILL_POLL_MS;
}

/**
 * POS / Admin printer pill (print-jobs.md § POS print status):
 * - hidden while loading (`null`) or when the shop has no agents; printers set to print
 *   nothing (routing `none`, § Printer map) are left out, so they never turn it amber;
 * - `app-offline` "Print app offline" when no agent `is_online` (stale rows of a retired
 *   computer are ignored while any agent is up);
 * - `offline` "Printer offline" when a running agent cannot reach its printer — even when
 *   another agent's printer is fine, because that station's KOTs would fail;
 * - `offline` "Printer not checked" when every running agent reports `unknown` (app just
 *   started, or no printer chosen in the app);
 * - `online` "Printer online" otherwise.
 */
export function printerPillState(
  allAgents:
    | (Pick<
        PrintAgent,
        | "agent_id"
        | "device_label"
        | "is_online"
        | "printer_status"
        | "printer_online"
        | "printer_error"
        | "meta"
      > &
        Partial<Pick<PrintAgent, "routing" | "prints_nothing">>)[]
    | null
    | undefined,
): PrinterPillState {
  const agents = (allAgents || []).filter((a) => !a.prints_nothing && a.routing !== "none");
  if (agents.length === 0) return HIDDEN_PILL;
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

/* ---- Printer map (print-jobs.md § Printer map (superadmin), 2026-10-18) ---- */

/** Admin → Printer "Prints:" for a printer that was never set up (routing `all`). */
export const PRINTS_EVERYTHING_LABEL = "Everything (not set up yet)";

/**
 * What a printer prints, in plain words for Admin → Printer:
 * `["Bills", "Cash drawer", "KOT", "KOT: Juice counter", "Supplier"]`. `[]` = nothing (superadmin ticked
 * nothing, routing `none`); `[PRINTS_EVERYTHING_LABEL]` for a printer never set up (routing
 * `all`). "Cash drawer" needs the bills station's branch to have the drawer on.
 */
export function agentPrintsLabels(
  agent: Pick<PrintAgent, "routing" | "stations" | "prints_nothing">,
  branches: readonly Pick<BranchPrintSettings, "branch_id" | "cash_drawer_enabled">[] = [],
): string[] {
  if (agent.prints_nothing || agent.routing === "none") return [];
  if (agent.routing === "all") return [PRINTS_EVERYTHING_LABEL];
  const drawerOn = new Set(branches.filter((b) => b.cash_drawer_enabled).map((b) => b.branch_id));
  let bills = false;
  let drawer = false;
  let kot = false;
  let supplier = false;
  const sections: string[] = [];
  for (const s of agent.stations || []) {
    if (s.is_supplier) {
      supplier = true;
      continue;
    }
    if (s.is_receipt) {
      bills = true;
      if (drawerOn.has(s.branch_id)) drawer = true;
    }
    if (s.is_default_kitchen) kot = true;
    if (!s.is_receipt && !s.is_default_kitchen) {
      const label = `KOT: ${s.name}`;
      if (!sections.includes(label)) sections.push(label);
    }
  }
  return [
    ...(bills ? ["Bills"] : []),
    ...(drawer ? ["Cash drawer"] : []),
    ...(kot ? ["KOT"] : []),
    ...sections,
    ...(supplier ? ["Supplier"] : []),
  ];
}

/** "Bills, Cash drawer, KOT" · "Nothing" · "Everything (not set up yet)". */
export function agentPrintsText(
  agent: Pick<PrintAgent, "routing" | "stations" | "prints_nothing">,
  branches: readonly Pick<BranchPrintSettings, "branch_id" | "cash_drawer_enabled">[] = [],
): string {
  const labels = agentPrintsLabels(agent, branches);
  return labels.length ? labels.join(", ") : "Nothing";
}

const TRANSPORT_LABELS: Record<string, string> = {
  usb: "USB",
  network: "LAN",
  lan: "LAN",
  tcp: "LAN",
  bluetooth: "Bluetooth",
  bt: "Bluetooth",
  rfcomm: "Bluetooth",
  "dry-run": "Test mode",
  auto: "Auto",
};

/** "usb" → "USB", "network" → "LAN", "bluetooth" → "Bluetooth"; unknown values as sent. */
export function printerTransportLabel(transport: string | null | undefined): string {
  const t = (transport || "").trim();
  return TRANSPORT_LABELS[t.toLowerCase()] || t;
}

const TRANSPORT_LABELS_EXTRA: Record<string, string> = { cups: "Mac printer", windows: "Windows printer" };

/** "usb" → "USB", "cups" → "Mac printer" (print app 1.0.0); unknown values as sent. */
export function printerConnectionLabel(transport: string | null | undefined): string {
  const t = (transport || "").trim().toLowerCase();
  return TRANSPORT_LABELS_EXTRA[t] || printerTransportLabel(transport);
}

/** Labels older print apps sent as device_label: not names a person chose. */
const GENERIC_DEVICE_LABELS = new Set([
  "", "escpos", "foodchow-auto", "foodchow-usb", "foodchow-bt", "foodchow-wifi",
  "usb-printer", "bluetooth-printer", "test",
]);

/**
 * The printer's name on a card: what the shop called it in the print app (1.0.0 sends it as
 * device_label, e.g. "Kitchen printer"), else its agent_id.
 */
export function printerDisplayName(row: Pick<PrintAgent, "agent_id" | "device_label">): string {
  const label = (row.device_label || "").trim();
  if (GENERIC_DEVICE_LABELS.has(label.toLowerCase()) || /^[\d.]+:\d+$/.test(label)) return row.agent_id;
  return label;
}

/** The computer a printer is on (print app ≥ 1.0.0 heartbeat `meta.computer`), else null. */
export function printerComputer(row: Pick<PrintAgent, "meta">): string | null {
  const computer = row.meta?.computer;
  return typeof computer === "string" && computer.trim() ? computer.trim() : null;
}

const OS_LABELS: Record<string, string> = { darwin: "Mac", windows: "Windows", linux: "Linux" };

/** Heartbeat os_name → "Mac" / "Windows" / "Linux" (anything else as sent). */
export function printerOsLabel(os: string | null | undefined): string {
  return OS_LABELS[(os || "").toLowerCase()] || os || "";
}

export type PrinterGroup<T> = { key: string; title: string; rows: T[] };

/**
 * Superadmin → Printers: printers grouped by the computer they are on, in list order. Printers
 * from apps older than 1.0.0 (no computer) go last under "Older print apps". When no printer
 * says its computer there is one untitled group (the flat list as before).
 */
export function printerGroups<T extends Pick<PrintAgent, "meta" | "os_name" | "agent_version">>(
  rows: T[],
): PrinterGroup<T>[] {
  if (!rows.some((r) => printerComputer(r))) return [{ key: "", title: "", rows }];
  const groups: PrinterGroup<T>[] = [];
  const older: T[] = [];
  for (const row of rows) {
    const computer = printerComputer(row);
    if (!computer) {
      older.push(row);
      continue;
    }
    let group = groups.find((g) => g.key === computer);
    if (!group) {
      const os = printerOsLabel(row.os_name);
      const app = row.agent_version ? `MeelMate Print ${row.agent_version}` : "";
      group = { key: computer, title: [computer, os, app].filter(Boolean).join(" · "), rows: [] };
      groups.push(group);
    }
    group.rows.push(row);
  }
  if (older.length) groups.push({ key: "~older", title: "Older print apps", rows: older });
  return groups;
}

export type PrinterMapBranch = { id: string; name: string; is_default: boolean };

/** Active category; `print_station` = the code of the KOT section it is in, or "". */
export type PrinterMapCategory = { id: string; name: string; print_station: string };

/** A KOT section: a station that is neither the bills nor the main KOT station. */
export type KotSection = {
  id: string;
  branch_id: string;
  code: string;
  name: string;
  category_ids: string[];
  /** Single menu items in the section (slice 4); their own section wins over the category's. */
  item_ids?: string[];
};

/** Active menu item a KOT section can pick; `print_station` = the section code it is in, or "". */
export type PrinterMapItem = { id: string; name: string; category_id: string | null; print_station: string };

/** "Juices, Shakes + Masala Tea, Lime soda" — what a KOT section prints ("" when nothing). */
export function kotSectionSummary(
  section: Pick<KotSection, "category_ids" | "item_ids">,
  categories: readonly Pick<PrinterMapCategory, "id" | "name">[],
  items: readonly Pick<PrinterMapItem, "id" | "name">[] = [],
): string {
  const catName = new Map(categories.map((c) => [c.id, c.name]));
  const itemName = new Map(items.map((i) => [i.id, i.name]));
  const cats = section.category_ids.map((id) => catName.get(id)).filter(Boolean).join(", ");
  const its = (section.item_ids || []).map((id) => itemName.get(id)).filter(Boolean).join(", ");
  return [cats, its ? (cats ? `+ ${its}` : its) : ""].filter(Boolean).join(" ");
}

/** Menu items whose name contains `query` (case-insensitive), menu order, at most `limit`. */
export function matchMenuItems<T extends Pick<PrinterMapItem, "name">>(
  items: readonly T[],
  query: string,
  limit = 30,
): T[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  return items.filter((i) => i.name.toLowerCase().includes(q)).slice(0, limit);
}

/** Supplier slip on an add-on: only the new items, or the full order again (one choice per shop). */
export type SupplierAddonChoice = "new_items" | "full_order";
/** Supplier slip on a cancel: a small cancel slip, the full order with the item crossed, or none. */
export type SupplierCancelChoice = "small" | "full_order" | "none";
export type SupplierChoices = { addon: SupplierAddonChoice; cancel: SupplierCancelChoice };

/** The shop's supplier slip choices as the server sent them (an older server sends none). */
export function supplierChoices(map: Pick<PrinterMap, "supplier_addon" | "supplier_cancel">): SupplierChoices {
  return {
    addon: map.supplier_addon === "full_order" ? "full_order" : "new_items",
    cancel: map.supplier_cancel === "full_order" || map.supplier_cancel === "none" ? map.supplier_cancel : "small",
  };
}

/** A table a supplier printer can pick (§ Supplier printer → Tables); `name` = name or code. */
export type PrinterMapTable = { id: string; branch_id: string | null; name: string };

/** set = has ticks; default = never set up (prints what no other printer takes); nothing = no ticks. */
export type PrinterMapMode = "set" | "default" | "nothing";

/** Thermal paper width (print-jobs.md § Paper width). */
export type PaperMm = 58 | 80;

/** Agent version that prints on the paper superadmin sets (older apps keep their config). */
export const PAPER_AGENT_VERSION = "0.8.0";

/** 58 / 80 → that; anything else (an older server, junk) → null. */
export function cleanPaperMm(value: unknown): PaperMm | null {
  return value === 58 || value === 80 ? value : null;
}

/** The Paper select's first option: "From the print app (58 mm)" when the app reported its paper. */
export function paperFromAppLabel(reported: unknown): string {
  const mm = cleanPaperMm(reported);
  return mm ? `From the print app (${mm} mm)` : "From the print app";
}

export type PrinterMapRow = Pick<
  PrintAgent,
  | "id"
  | "agent_id"
  | "device_label"
  | "transport"
  | "os_name"
  | "agent_version"
  | "is_online"
  | "printer_status"
  | "meta"
  | "last_seen"
  | "last_poll_at"
> & {
  printer_online: boolean;
  printer_error: string;
  branch_id: string;
  mode: PrinterMapMode;
  bills: boolean;
  kot: boolean;
  cash_drawer: boolean;
  drawer_pin: 0 | 1;
  section_ids: string[];
  /** Supplier printer: a copy of every KOT of its branch; several printers may have it. */
  supplier: boolean;
  /** Tables it takes: null = all tables; else the picked ids (+ `supplier_takeaway`). */
  supplier_tables: string[] | null;
  /** Orders with no table (takeaway, token, Counter) when it picks tables. */
  supplier_takeaway: boolean;
  /** agent ≥ 0.4.0; older apps print everything whatever is ticked. */
  supports_routing: boolean;
  /** Paper superadmin set; null = the print app's own setting (§ Paper width). */
  paper_mm: PaperMm | null;
  /** What the app last said it prints on (heartbeat meta), null when unknown. */
  reported_paper_mm: PaperMm | null;
  /** agent ≥ 0.8.0; older apps keep their own paper setting. */
  supports_paper: boolean;
  /** Paper low warning (§ Paper low + printer check) — optional until every server sends it. */
  paper_low_enabled?: boolean;
  /** Metres; null = default by paper (80 mm → 50, 58 mm → 25). A DecimalField may come as "50.00". */
  roll_length_m?: number | string | null;
  /** Warn when this many bills or fewer are left (1–50, default 5). */
  paper_low_bills?: number;
  paper?: PaperState | null;
  /** What "Check printer" in the print app found; null = not checked yet. */
  capabilities?: PrinterCapabilities | null;
  /* 1.2.7 per-printer switches (§ Printer setup checklist + 1.2.7 extras) — optional for older servers. */
  backup_route_enabled?: boolean;
  backup_route?: BackupRoute | null;
  backup_printer_id?: string | null;
  self_check_enabled?: boolean;
  kot_buzzer?: boolean;
  reprint_last_enabled?: boolean;
  printer_warning?: string;
  self_check?: SelfCheck | null;
  setup?: PrinterSetup | null;
};

export type PrinterMap = {
  /** The map was saved at least once (some branch `routing_managed`). */
  managed: boolean;
  print_job_timeout_seconds: number;
  /** Paper for bills printed from the browser when no print app's paper is known for Bills (§ Paper width). */
  receipt_paper_mm: PaperMm;
  branches: PrinterMapBranch[];
  categories: PrinterMapCategory[];
  sections: KotSection[];
  /** Active tables a supplier printer can pick (an older server sends none). */
  tables?: PrinterMapTable[];
  /** Active menu items a KOT section can pick (an older server sends none). */
  items?: PrinterMapItem[];
  /** Shop choices for supplier slips (§ Supplier printer → Shop choices). */
  supplier_addon?: SupplierAddonChoice;
  supplier_cancel?: SupplierCancelChoice;
  printers: PrinterMapRow[];
};

/** Paper low fields of a card as typed (validated on Save). */
export type PaperLowDraft = {
  paper_low_enabled: boolean;
  /** Roll length in metres as typed; "" = default by paper. */
  roll_length_text: string;
  /** Warn at (bills) as typed. */
  warn_bills_text: string;
};

/** 1.2.7 switches of a card (§ Printer setup checklist + 1.2.7 extras). */
export type PrinterFeaturesDraft = {
  backup_route_enabled: boolean;
  /** "host:port" of the WiFi / LAN route; "" = none picked. */
  backup_route_key: string;
  /** Another printer of the shop; "" = none. */
  backup_printer_id: string;
  self_check_enabled: boolean;
  kot_buzzer: boolean;
  reprint_last_enabled: boolean;
};

/** The editable part of a printer card. */
export type PrinterTicks = PaperLowDraft & PrinterFeaturesDraft & Pick<
  PrinterMapRow,
  | "branch_id"
  | "bills"
  | "kot"
  | "cash_drawer"
  | "drawer_pin"
  | "section_ids"
  | "supplier"
  | "supplier_tables"
  | "supplier_takeaway"
  | "paper_mm"
>;

/** Superadmin's unsaved ticks, by printer (`PrinterMapRow.id`). */
export type PrinterMapDraft = Record<string, PrinterTicks>;

/** One tick on a printer card. Bills, KOT and each section are one-printer-per-branch;
 * Supplier is not (any number of supplier printers). */
export type PrinterTickKey = "bills" | "cash_drawer" | "kot" | "supplier" | `section:${string}`;

export type PrinterMapPutRow = {
  id: string;
  branch_id?: string;
  bills: boolean;
  kot: boolean;
  cash_drawer: boolean;
  drawer_pin?: 0 | 1;
  section_ids?: string[];
  supplier?: boolean;
  /** Sent with `supplier` only: null = all tables. */
  supplier_tables?: string[] | null;
  supplier_takeaway?: boolean;
  /** Missing = unchanged; null = the app's own setting. Any app version (older apps keep their
   * config until updated, but bills printed from the browser use it). */
  paper_mm?: PaperMm | null;
  /** § Paper low + printer check: missing = unchanged. */
  paper_low_enabled?: boolean;
  /** 5–300 m, null = default by paper. */
  roll_length_m?: number | null;
  /** 1–50. */
  paper_low_bills?: number;
  /* 1.2.7 switches: missing = unchanged. */
  backup_route_enabled?: boolean;
  backup_route?: BackupRoute | null;
  backup_printer_id?: string | null;
  self_check_enabled?: boolean;
  kot_buzzer?: boolean;
  reprint_last_enabled?: boolean;
};

export type PrinterMapPut = {
  printers: PrinterMapPutRow[];
  supplier_addon?: SupplierAddonChoice;
  supplier_cancel?: SupplierCancelChoice;
  print_job_timeout_seconds?: number;
  receipt_paper_mm?: PaperMm;
};

/** PUT without `printers` (a shop with no print app): shop settings only, routing untouched. */
export type PrinterMapSettingsPut = { receipt_paper_mm?: PaperMm; print_job_timeout_seconds?: number };

export const PRINT_TIMEOUT_MIN = 5;
export const PRINT_TIMEOUT_MAX = 600;

/** Slip timeout field → seconds, or null when not a whole number from 5 to 600. */
export function parsePrintTimeout(value: string): number | null {
  const text = value.trim();
  if (!/^\d+$/.test(text)) return null;
  const n = Number(text);
  return n >= PRINT_TIMEOUT_MIN && n <= PRINT_TIMEOUT_MAX ? n : null;
}

export function sectionTickKey(sectionId: string): PrinterTickKey {
  return `section:${sectionId}`;
}

/** A card's ticks as the server sent them (Cash drawer only with Bills). */
export function printerTicks(
  row: Omit<PrinterTicks, keyof PaperLowDraft | keyof PrinterFeaturesDraft> &
    Partial<
      Pick<
        PrinterMapRow,
        | "paper_low_enabled"
        | "roll_length_m"
        | "paper_low_bills"
        | "backup_route_enabled"
        | "backup_route"
        | "backup_printer_id"
        | "self_check_enabled"
        | "kot_buzzer"
        | "reprint_last_enabled"
      >
    >,
): PrinterTicks {
  return {
    // The server may send null when it cannot place the printer in a branch.
    branch_id: row.branch_id || "",
    bills: row.bills,
    kot: row.kot,
    cash_drawer: row.bills && row.cash_drawer,
    drawer_pin: row.drawer_pin === 1 ? 1 : 0,
    section_ids: [...(row.section_ids || [])],
    // An older server sends no `supplier` / table picks.
    supplier: row.supplier === true,
    supplier_tables: Array.isArray(row.supplier_tables) ? [...row.supplier_tables] : null,
    supplier_takeaway: row.supplier_takeaway !== false,
    paper_mm: cleanPaperMm(row.paper_mm),
    paper_low_enabled: row.paper_low_enabled !== false,
    roll_length_text: rollLengthText(row.roll_length_m),
    warn_bills_text: String(row.paper_low_bills ?? PAPER_LOW_BILLS_DEFAULT),
    // Contract defaults when an older server sends nothing.
    backup_route_enabled: row.backup_route_enabled === true,
    backup_route_key: routeKey(row.backup_route),
    backup_printer_id: row.backup_printer_id || "",
    self_check_enabled: row.self_check_enabled !== false,
    kot_buzzer: row.kot_buzzer === true,
    reprint_last_enabled: row.reprint_last_enabled !== false,
  };
}

export function printerMapDraft(rows: readonly PrinterMapRow[]): PrinterMapDraft {
  return Object.fromEntries(rows.map((r) => [r.id, printerTicks(r)]));
}

/** The draft ticks of a printer, else what the server sent (a printer that showed up while editing). */
export function draftTicks(draft: PrinterMapDraft, row: PrinterMapRow): PrinterTicks {
  return draft[row.id] ?? printerTicks(row);
}

export function isTicked(ticks: PrinterTicks, key: PrinterTickKey): boolean {
  if (key === "bills") return ticks.bills;
  if (key === "kot") return ticks.kot;
  if (key === "cash_drawer") return ticks.bills && ticks.cash_drawer;
  if (key === "supplier") return ticks.supplier;
  return ticks.section_ids.includes(key.slice("section:".length));
}

function withTick(ticks: PrinterTicks, key: PrinterTickKey, on: boolean): PrinterTicks {
  const next = { ...ticks, section_ids: [...ticks.section_ids] };
  if (key === "bills") {
    next.bills = on;
    if (!on) next.cash_drawer = false;
  } else if (key === "kot") {
    next.kot = on;
  } else if (key === "cash_drawer") {
    next.cash_drawer = on && next.bills;
  } else if (key === "supplier") {
    next.supplier = on;
  } else {
    const id = key.slice("section:".length);
    next.section_ids = on
      ? next.section_ids.includes(id)
        ? next.section_ids
        : [...next.section_ids, id]
      : next.section_ids.filter((s) => s !== id);
  }
  return next;
}

/** Ticks one printer per branch may hold. */
function exclusiveKeys(ticks: PrinterTicks): PrinterTickKey[] {
  return [
    ...(ticks.bills ? (["bills"] as const) : []),
    ...(ticks.kot ? (["kot"] as const) : []),
    ...ticks.section_ids.map(sectionTickKey),
  ];
}

/** Untick `keys` on the other printers of `printerId`'s branch; returns their agent ids. */
function claim(
  rows: readonly PrinterMapRow[],
  draft: PrinterMapDraft,
  printerId: string,
  keys: readonly PrinterTickKey[],
): string[] {
  const mine = draft[printerId];
  const movedFrom: string[] = [];
  if (!mine) return movedFrom;
  for (const other of rows) {
    if (other.id === printerId) continue;
    let ticks = draftTicks(draft, other);
    if (ticks.branch_id !== mine.branch_id) continue;
    let lost = false;
    for (const key of keys) {
      if (!isTicked(ticks, key)) continue;
      ticks = withTick(ticks, key, false);
      lost = true;
    }
    if (lost) {
      draft[other.id] = ticks;
      movedFrom.push(printerDisplayName(other));
    }
  }
  return movedFrom;
}

export type PrinterMapChange = {
  draft: PrinterMapDraft;
  /** agent_id of every printer the tick was taken from ("Moved from kitchen-pc"). */
  movedFrom: string[];
};

/**
 * Tick / untick one box on a printer card. Bills, KOT and each KOT section print on one
 * printer per branch, so ticking one here unticks it on the branch's other printers (named
 * in `movedFrom`). Supplier never moves: every supplier printer gets its own copy. Unticking
 * Bills also unticks Cash drawer; Cash drawer cannot be ticked without Bills.
 */
export function setPrinterTick(
  rows: readonly PrinterMapRow[],
  draft: PrinterMapDraft,
  printerId: string,
  key: PrinterTickKey,
  on: boolean,
): PrinterMapChange {
  const row = rows.find((r) => r.id === printerId);
  if (!row) return { draft, movedFrom: [] };
  const next: PrinterMapDraft = { ...draft };
  next[printerId] = withTick(draftTicks(draft, row), key, on);
  const movedFrom =
    on && key !== "cash_drawer" && key !== "supplier" ? claim(rows, next, printerId, [key]) : [];
  return { draft: next, movedFrom };
}

/** Drawer kick pin for the cash drawer on this printer (0 = pin 2, 1 = pin 5). */
export function setPrinterDrawerPin(
  rows: readonly PrinterMapRow[],
  draft: PrinterMapDraft,
  printerId: string,
  pin: 0 | 1,
): PrinterMapDraft {
  const row = rows.find((r) => r.id === printerId);
  if (!row) return draft;
  return { ...draft, [printerId]: { ...draftTicks(draft, row), drawer_pin: pin } };
}

/** Paper for this printer: 58 / 80, or null = the print app's own setting. */
export function setPrinterPaper(
  rows: readonly PrinterMapRow[],
  draft: PrinterMapDraft,
  printerId: string,
  paper: PaperMm | null,
): PrinterMapDraft {
  const row = rows.find((r) => r.id === printerId);
  if (!row) return draft;
  return { ...draft, [printerId]: { ...draftTicks(draft, row), paper_mm: cleanPaperMm(paper) } };
}

/**
 * Move a printer to another branch. KOT sections of the old branch are dropped; Bills / KOT
 * come along and take over from the new branch's printer that had them (`movedFrom`).
 */
export function setPrinterBranch(
  rows: readonly PrinterMapRow[],
  draft: PrinterMapDraft,
  printerId: string,
  branchId: string,
  sections: readonly Pick<KotSection, "id" | "branch_id">[],
): PrinterMapChange {
  const row = rows.find((r) => r.id === printerId);
  if (!row) return { draft, movedFrom: [] };
  const was = draftTicks(draft, row);
  if (was.branch_id === branchId) return { draft, movedFrom: [] };
  const inBranch = new Set(sections.filter((s) => s.branch_id === branchId).map((s) => s.id));
  const next: PrinterMapDraft = { ...draft };
  next[printerId] = {
    ...was,
    branch_id: branchId,
    section_ids: was.section_ids.filter((id) => inBranch.has(id)),
    // The old branch's tables are not in the new one: back to all tables.
    supplier_tables: null,
    supplier_takeaway: true,
  };
  const movedFrom = claim(rows, next, printerId, exclusiveKeys(next[printerId]));
  return { draft: next, movedFrom };
}

/** Ticks as the server would apply them: sections of the printer's branch only, sorted;
 * table picks of its branch in table order, and only while Supplier is ticked. */
function cleanTicks(
  ticks: PrinterTicks,
  sections: readonly Pick<KotSection, "id" | "branch_id">[],
  tables?: readonly PrinterMapTable[],
): PrinterTicks {
  const valid = new Set(sections.filter((s) => s.branch_id === ticks.branch_id).map((s) => s.id));
  let picked = ticks.supplier ? ticks.supplier_tables : null;
  if (picked && tables) {
    const mine = new Set(picked);
    picked = branchTables(tables, ticks.branch_id)
      .filter((t) => mine.has(t.id))
      .map((t) => t.id);
  }
  return {
    ...ticks,
    cash_drawer: ticks.bills && ticks.cash_drawer,
    section_ids: ticks.section_ids.filter((id) => valid.has(id)).sort(),
    supplier_tables: picked,
    supplier_takeaway: ticks.supplier ? ticks.supplier_takeaway : true,
  };
}

function sameList(a: readonly string[] | null, b: readonly string[] | null): boolean {
  if (a === null || b === null) return a === b;
  return a.length === b.length && a.every((id, i) => id === b[i]);
}

function sameTicks(a: PrinterTicks, b: PrinterTicks): boolean {
  return (
    a.branch_id === b.branch_id &&
    a.bills === b.bills &&
    a.kot === b.kot &&
    a.cash_drawer === b.cash_drawer &&
    a.supplier === b.supplier &&
    sameList(a.supplier_tables, b.supplier_tables) &&
    a.supplier_takeaway === b.supplier_takeaway &&
    // The pin only matters while the drawer is ticked.
    (!a.cash_drawer || a.drawer_pin === b.drawer_pin) &&
    a.section_ids.length === b.section_ids.length &&
    a.section_ids.every((id, i) => id === b.section_ids[i]) &&
    (a.paper_mm ?? null) === (b.paper_mm ?? null) &&
    a.paper_low_enabled === b.paper_low_enabled &&
    sameTyped(parseRollLength(a.roll_length_text), a.roll_length_text, parseRollLength(b.roll_length_text), b.roll_length_text) &&
    sameTyped(parseWarnBills(a.warn_bills_text), a.warn_bills_text, parseWarnBills(b.warn_bills_text), b.warn_bills_text) &&
    a.backup_route_enabled === b.backup_route_enabled &&
    a.backup_route_key === b.backup_route_key &&
    a.backup_printer_id === b.backup_printer_id &&
    a.self_check_enabled === b.self_check_enabled &&
    a.kot_buzzer === b.kot_buzzer &&
    a.reprint_last_enabled === b.reprint_last_enabled
  );
}

/** Change a card's 1.2.7 switches. */
export function setPrinterFeatures(
  rows: readonly PrinterMapRow[],
  draft: PrinterMapDraft,
  printerId: string,
  change: Partial<PrinterFeaturesDraft>,
): PrinterMapDraft {
  const row = rows.find((r) => r.id === printerId);
  if (!row) return draft;
  return { ...draft, [printerId]: { ...draftTicks(draft, row), ...change } };
}


/** Two typed numbers are the same when both parse to the same value (or read the same when invalid). */
function sameTyped<T>(a: T | "invalid", aText: string, b: T | "invalid", bText: string): boolean {
  if (a === "invalid" || b === "invalid") return aText.trim() === bText.trim();
  return a === b;
}

/** The first printer whose Roll length / Warn at can't be saved, with what is wrong. */
export function paperLowDraftError(
  rows: readonly PrinterMapRow[],
  draft: PrinterMapDraft,
): { row: PrinterMapRow; field: "roll" | "warn" } | null {
  for (const row of rows) {
    const t = draftTicks(draft, row);
    if (parseRollLength(t.roll_length_text) === "invalid") return { row, field: "roll" };
    if (parseWarnBills(t.warn_bills_text) === "invalid") return { row, field: "warn" };
  }
  return null;
}

/** Change a card's paper low switch / fields. */
export function setPrinterPaperLow(
  rows: readonly PrinterMapRow[],
  draft: PrinterMapDraft,
  printerId: string,
  change: Partial<PaperLowDraft>,
): PrinterMapDraft {
  const row = rows.find((r) => r.id === printerId);
  if (!row) return draft;
  return { ...draft, [printerId]: { ...draftTicks(draft, row), ...change } };
}

/** Any card's ticks differ from what the server sent. */
export function printerMapDirty(
  map: Pick<PrinterMap, "printers" | "sections" | "tables">,
  draft: PrinterMapDraft,
): boolean {
  return map.printers.some(
    (row) =>
      !sameTicks(
        cleanTicks(draftTicks(draft, row), map.sections, map.tables),
        cleanTicks(printerTicks(row), map.sections, map.tables),
      ),
  );
}

/** Paper low fields for the PUT row; a field that doesn't parse is left out (= unchanged). */
function paperLowPut(t: PaperLowDraft): Pick<PrinterMapPutRow, "paper_low_enabled" | "roll_length_m" | "paper_low_bills"> {
  const roll = parseRollLength(t.roll_length_text);
  const warn = parseWarnBills(t.warn_bills_text);
  return {
    paper_low_enabled: t.paper_low_enabled,
    ...(roll === "invalid" ? {} : { roll_length_m: roll }),
    ...(warn === "invalid" ? {} : { paper_low_bills: warn }),
  };
}

/** 1.2.7 switches for the PUT row (never self as backup printer). */
function featuresPut(t: PrinterFeaturesDraft, selfId: string): Pick<
  PrinterMapPutRow,
  | "backup_route_enabled"
  | "backup_route"
  | "backup_printer_id"
  | "self_check_enabled"
  | "kot_buzzer"
  | "reprint_last_enabled"
> {
  const route = routeFromKey(t.backup_route_key);
  return {
    backup_route_enabled: t.backup_route_enabled && !!route,
    backup_route: route,
    backup_printer_id: t.backup_printer_id && t.backup_printer_id !== selfId ? t.backup_printer_id : null,
    self_check_enabled: t.self_check_enabled,
    kot_buzzer: t.kot_buzzer,
    reprint_last_enabled: t.reprint_last_enabled,
  };
}

/**
 * `PUT /ops/tenants/<id>/printer-map/` body: every printer on the map (a printer left out
 * would be set to print nothing), sections limited to the printer's branch.
 */
export function printerMapPutBody(
  map: Pick<PrinterMap, "printers" | "sections" | "tables">,
  draft: PrinterMapDraft,
  timeoutSeconds?: number | null,
  receiptPaperMm?: PaperMm | null,
  supplier?: SupplierChoices | null,
): PrinterMapPut {
  const printers = map.printers.map((row): PrinterMapPutRow => {
    const t = cleanTicks(draftTicks(draft, row), map.sections, map.tables);
    return {
      id: row.id,
      ...(t.branch_id ? { branch_id: t.branch_id } : {}),
      bills: t.bills,
      kot: t.kot,
      cash_drawer: t.cash_drawer,
      drawer_pin: t.drawer_pin,
      section_ids: t.section_ids,
      supplier: t.supplier,
      ...(t.supplier ? { supplier_tables: t.supplier_tables, supplier_takeaway: t.supplier_takeaway } : {}),
      paper_mm: t.paper_mm ?? null,
      // Only to a server that sends the paper low fields (§ Paper low + printer check).
      ...(row.paper_low_enabled === undefined ? {} : paperLowPut(t)),
      ...(row.backup_route_enabled === undefined ? {} : featuresPut(t, row.id)),
    };
  });
  return {
    printers,
    ...(timeoutSeconds == null ? {} : { print_job_timeout_seconds: timeoutSeconds }),
    ...(receiptPaperMm == null ? {} : { receipt_paper_mm: receiptPaperMm }),
    ...(supplier == null ? {} : { supplier_addon: supplier.addon, supplier_cancel: supplier.cancel }),
  };
}

/**
 * Poll while the superadmin has unsaved ticks: take live status (online, printer problem,
 * last seen, version, reported paper) and sections from `next`, but keep each known printer's
 * ticks, paper, branch, mode and card order from `prev`. New printers are added at the end;
 * removed ones dropped.
 */
export function mergePrinterMapStatus(prev: PrinterMap, next: PrinterMap): PrinterMap {
  const fresh = new Map(next.printers.map((p) => [p.id, p]));
  const known = new Set(prev.printers.map((p) => p.id));
  const kept = prev.printers
    .filter((p) => fresh.has(p.id))
    .map((was): PrinterMapRow => {
      const now = fresh.get(was.id)!;
      return {
        ...now,
        branch_id: was.branch_id,
        mode: was.mode,
        bills: was.bills,
        kot: was.kot,
        cash_drawer: was.cash_drawer,
        drawer_pin: was.drawer_pin,
        section_ids: was.section_ids,
        supplier: was.supplier,
        supplier_tables: was.supplier_tables,
        supplier_takeaway: was.supplier_takeaway,
        paper_mm: was.paper_mm,
        paper_low_enabled: was.paper_low_enabled,
        roll_length_m: was.roll_length_m,
        paper_low_bills: was.paper_low_bills,
        backup_route_enabled: was.backup_route_enabled,
        backup_route: was.backup_route,
        backup_printer_id: was.backup_printer_id,
        self_check_enabled: was.self_check_enabled,
        kot_buzzer: was.kot_buzzer,
        reprint_last_enabled: was.reprint_last_enabled,
      };
    });
  return { ...next, printers: [...kept, ...next.printers.filter((p) => !known.has(p.id))] };
}

/* ---- Supplier printer → Tables (print-jobs.md § Supplier printer, 2026-11-02 slice 2) ---- */

/** Tables of a branch; a table with no branch counts as the default branch's (server does that). */
export function branchTables(tables: readonly PrinterMapTable[], branchId: string): PrinterMapTable[] {
  return tables.filter((t) => t.branch_id === branchId);
}

/** "All tables" (null) or "Pick tables" (start with nothing picked, Takeaway & counter kept). */
export function setSupplierAllTables(
  rows: readonly PrinterMapRow[],
  draft: PrinterMapDraft,
  printerId: string,
  all: boolean,
): PrinterMapDraft {
  const row = rows.find((r) => r.id === printerId);
  if (!row) return draft;
  const was = draftTicks(draft, row);
  if (all === (was.supplier_tables === null)) return draft;
  return { ...draft, [printerId]: { ...was, supplier_tables: all ? null : [] } };
}

/** Pick / unpick one table on a supplier printer that picks tables. */
export function setSupplierTable(
  rows: readonly PrinterMapRow[],
  draft: PrinterMapDraft,
  printerId: string,
  tableId: string,
  on: boolean,
): PrinterMapDraft {
  const row = rows.find((r) => r.id === printerId);
  if (!row) return draft;
  const was = draftTicks(draft, row);
  const picked = was.supplier_tables ?? [];
  const next = on
    ? picked.includes(tableId)
      ? picked
      : [...picked, tableId]
    : picked.filter((id) => id !== tableId);
  return { ...draft, [printerId]: { ...was, supplier_tables: next } };
}

/** Takeaway & counter (orders with no table) on a supplier printer that picks tables. */
export function setSupplierTakeaway(
  rows: readonly PrinterMapRow[],
  draft: PrinterMapDraft,
  printerId: string,
  on: boolean,
): PrinterMapDraft {
  const row = rows.find((r) => r.id === printerId);
  if (!row) return draft;
  return { ...draft, [printerId]: { ...draftTicks(draft, row), supplier_takeaway: on } };
}

/** A picking supplier printer with no table and no Takeaway & counter (the server refuses it). */
export function supplierPickEmpty(ticks: PrinterTicks): boolean {
  return ticks.supplier && ticks.supplier_tables !== null && ticks.supplier_tables.length === 0 && !ticks.supplier_takeaway;
}

/** "Takeaway & counter" — orders with no table. */
export const SUPPLIER_TAKEAWAY_LABEL = "Takeaway & counter";

/**
 * What no supplier printer of `branchId` takes, with the draft ticks: table names in table
 * order + `takeaway`. null when the branch has no supplier printer or one takes all tables
 * (nothing to warn about).
 */
export function supplierGaps(
  map: Pick<PrinterMap, "printers" | "tables">,
  draft: PrinterMapDraft,
  branchId: string,
): { tables: string[]; takeaway: boolean } | null {
  const suppliers = map.printers
    .map((row) => draftTicks(draft, row))
    .filter((t) => t.supplier && t.branch_id === branchId);
  if (suppliers.length === 0 || suppliers.some((t) => t.supplier_tables === null)) return null;
  const covered = new Set(suppliers.flatMap((t) => t.supplier_tables ?? []));
  const tables = branchTables(map.tables ?? [], branchId)
    .filter((t) => !covered.has(t.id))
    .map((t) => t.name);
  const takeaway = !suppliers.some((t) => t.supplier_takeaway);
  return tables.length || takeaway ? { tables, takeaway } : null;
}
