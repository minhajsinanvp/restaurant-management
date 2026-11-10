/**
 * Paper low + printer check (print-jobs.md § Paper low + printer check, agent 1.2.6).
 * Shared by POS (printer pill), Admin → Printer and Superadmin → shop → Printers.
 */

import { formatDateTime } from "@/lib/datetime";

export type PaperSensor = "near_end" | "ok" | "out" | "no_answer";

/** `paper` on agent rows and printer map rows; null when the warning is off. */
export type PaperState = {
  enabled: boolean;
  /** Sensor near end / out, or counter bills_left <= paper_low_bills. */
  low: boolean;
  /** Which one said low (sensor wins). */
  source: "sensor" | "counter" | null;
  bills_left: number | null;
  used_pct: number | null;
  /** Effective roll length (default applied). */
  roll_length_m: number;
  roll_started_at: string | null;
  sensor: PaperSensor | null;
};

export type PrinterConnection = {
  transport: "usb" | "network" | "bluetooth" | "windows" | "cups" | (string & {});
  label: string;
  address: string;
};

/** What the print app's "Check printer" found. */
export type PrinterCapabilities = {
  checked_at: string;
  answers_status: boolean;
  paper_sensor: "near_end" | "out_only" | "none" | "unknown";
  cover_sensor: boolean | null;
  cutter: "yes" | "no" | "unknown";
  drawer: "yes" | "no" | "unknown";
  paper_mm: 58 | 80 | null;
  connections: PrinterConnection[];
};

export const PAPER_LOW_BILLS_DEFAULT = 5;
export const PAPER_LOW_BILLS_MIN = 1;
export const PAPER_LOW_BILLS_MAX = 50;
export const ROLL_LENGTH_MIN = 5;
export const ROLL_LENGTH_MAX = 300;

/** Server default roll length: 80 mm → 50 m, 58 mm → 25 m. */
export function defaultRollLengthM(paperMm: number | null | undefined): number {
  return paperMm === 58 ? 25 : 50;
}

/** Roll length field → metres, null for empty (= default), or "invalid". */
export function parseRollLength(text: string): number | null | "invalid" {
  const t = text.trim().replace(",", ".");
  if (!t) return null;
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return "invalid";
  const n = Number(t);
  return n >= ROLL_LENGTH_MIN && n <= ROLL_LENGTH_MAX ? n : "invalid";
}

/** Warn at (bills) field → 1–50, or "invalid". Empty = the default 5. */
export function parseWarnBills(text: string): number | "invalid" {
  const t = text.trim();
  if (!t) return PAPER_LOW_BILLS_DEFAULT;
  if (!/^\d+$/.test(t)) return "invalid";
  const n = Number(t);
  return n >= PAPER_LOW_BILLS_MIN && n <= PAPER_LOW_BILLS_MAX ? n : "invalid";
}

/** A server roll length ("50.00" from a DecimalField, or a number) as field text. */
export function rollLengthText(value: number | string | null | undefined): string {
  if (value == null || value === "") return "";
  const n = Number(value);
  return Number.isFinite(n) ? String(n) : "";
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

export type PaperLineTone = "ok" | "warn" | "out";
export type PaperLine = { text: string; tone: PaperLineTone };

/**
 * Superadmin / Admin live line: "Roll 62% used · about 40 bills left · new roll 9 Nov, 10:12 am",
 * "Sensor: paper low", "Paper out". Null when the warning is off (or an older server).
 */
export function paperLine(paper: PaperState | null | undefined, timeZone?: string): PaperLine | null {
  if (!paper || !paper.enabled) return null;
  if (paper.sensor === "out") return { text: "Paper out", tone: "out" };
  if (paper.low && paper.source === "sensor") return { text: "Sensor: paper low", tone: "warn" };
  const parts: string[] = [];
  if (paper.used_pct != null) parts.push(`Roll ${Math.max(0, Math.min(100, paper.used_pct))}% used`);
  if (paper.bills_left != null) parts.push(`about ${plural(Math.max(0, paper.bills_left), "bill")} left`);
  if (paper.roll_started_at) {
    parts.push(
      `new roll ${formatDateTime(paper.roll_started_at, "", {
        year: undefined,
        ...(timeZone ? { timeZone } : {}),
      })}`,
    );
  }
  const tone: PaperLineTone = paper.low ? "warn" : "ok";
  if (!parts.length) return { text: paper.low ? "Paper low" : "Counting paper from the next slip", tone };
  const text = parts.join(" · ");
  return {
    text: paper.low ? `Paper low · ${text[0].toLowerCase()}${text.slice(1)}` : `${text[0].toUpperCase()}${text.slice(1)}`,
    tone,
  };
}

/** POS pill wording for a low printer (null when the paper is fine). */
export function posPaperLabel(paper: PaperState | null | undefined): PaperLine | null {
  if (!paper || !paper.enabled) return null;
  if (paper.sensor === "out") return { text: "Paper out", tone: "out" };
  if (!paper.low) return null;
  if (paper.source === "sensor") return { text: "Paper low · change the roll soon", tone: "warn" };
  if (paper.bills_left != null) {
    return { text: `Paper low · about ${plural(Math.max(0, paper.bills_left), "bill")} left`, tone: "warn" };
  }
  return { text: "Paper low", tone: "warn" };
}

type BillAgent = {
  id: string;
  agent_id: string;
  device_label?: string;
  routing?: string;
  prints_nothing?: boolean;
  stations?: readonly { is_receipt?: boolean }[];
  paper?: PaperState | null;
};

/** The printer prints Bills: a receipt station, or never set up (prints everything). */
export function agentPrintsBills(agent: BillAgent): boolean {
  if (agent.prints_nothing || agent.routing === "none") return false;
  if (agent.routing === "all") return true;
  return (agent.stations || []).some((s) => s.is_receipt);
}

export type PosPaperAlert = PaperLine & { agentPk: string; agentId: string; name: string };

/** The worst paper alert among the shop's bill printers: out first, then fewest bills left. */
export function posPaperAlert(agents: readonly BillAgent[] | null | undefined): PosPaperAlert | null {
  let best: { alert: PosPaperAlert; rank: number } | null = null;
  for (const a of agents || []) {
    if (!agentPrintsBills(a)) continue;
    const line = posPaperLabel(a.paper);
    if (!line) continue;
    const rank = line.tone === "out" ? -1 : a.paper?.source === "sensor" ? 0 : (a.paper?.bills_left ?? 0) + 1;
    if (!best || rank < best.rank) {
      const name = (a.device_label || "").trim() || a.agent_id;
      best = { alert: { ...line, agentPk: a.id, agentId: a.agent_id, name }, rank };
    }
  }
  return best?.alert ?? null;
}

const CONNECTION_LABELS: Record<string, string> = {
  usb: "USB",
  network: "Network",
  bluetooth: "Bluetooth",
  windows: "Windows printer",
  cups: "Mac printer",
};

/** "USB", "WiFi 192.168.1.50" — the app's own label first, then the address. */
export function connectionText(c: PrinterConnection): string {
  const label = (c.label || "").trim() || CONNECTION_LABELS[(c.transport || "").toLowerCase()] || c.transport;
  const address = (c.address || "").trim();
  return address && !label.includes(address) ? `${label} ${address}` : label;
}

/** Plain-word lines for the Printer check block. */
export const NOT_CHECKED_TEXT = "Not checked yet · open MeelMate Print → Check printer";

export function capabilityLines(caps: PrinterCapabilities | null | undefined): string[] {
  if (!caps) return [NOT_CHECKED_TEXT];
  const sensor =
    caps.paper_sensor === "near_end"
      ? "yes"
      : caps.paper_sensor === "none"
        ? "no"
        : caps.paper_sensor === "out_only"
          ? "not sure (only paper out seen so far)"
          : "not checked";
  const yesNo = (v: "yes" | "no" | "unknown", no = "no") => (v === "yes" ? "yes" : v === "no" ? no : "not checked");
  const lines = [
    `Paper-low sensor: ${sensor}`,
    `Cutter: ${yesNo(caps.cutter)}`,
    `Cash drawer: ${yesNo(caps.drawer, "none")}`,
    `Paper: ${caps.paper_mm ? `${caps.paper_mm} mm` : "not checked"}`,
  ];
  if (caps.cover_sensor != null) lines.push(`Cover sensor: ${caps.cover_sensor ? "yes" : "no"}`);
  const found = (caps.connections || []).map(connectionText).filter(Boolean);
  lines.push(`Found on: ${found.length ? found.join(", ") : "not checked"}`);
  return lines;
}
