/**
 * Plain audit rows (docs/v2/types/audit.md § Plain rows): the shop's Admin → Audit log and
 * Superadmin → Activity read the log as sentences. The server never prints a currency
 * symbol; money inside text is a `{m:<amount>}` token formatted here with the shop's
 * `currency_code` (shop page: the shop's own; Superadmin: `row.shop.currency_code`).
 */

import { formatMenuMoney, moneyUnits } from "@/lib/money";

/** Kinds with a tab (audit.md § Kinds). `other` rows only show under "All". */
export const AUDIT_KINDS = [
  "money_lost",
  "money_in",
  "cash_day",
  "menu",
  "staff",
  "settings",
  "sign_in",
  "orders",
] as const;

export type AuditTabKind = (typeof AUDIT_KINDS)[number];
export type AuditKind = AuditTabKind | "other";

const KIND_LABELS: Record<AuditKind, string> = {
  money_lost: "Money lost",
  money_in: "Money in",
  cash_day: "Cash & day",
  menu: "Menu & stock",
  staff: "Staff",
  settings: "Settings",
  sign_in: "Sign-ins",
  orders: "Orders & KOT",
  other: "Other",
};

/** Chip colour per kind (design C: lost = clay red, in = green, cash = amber …). */
const KIND_TONES: Record<AuditKind, string> = {
  money_lost: "lost",
  money_in: "in",
  cash_day: "cash",
  menu: "menu",
  staff: "staff",
  settings: "set",
  sign_in: "sign",
  orders: "kot",
  other: "kot",
};

export function isAuditTabKind(value: unknown): value is AuditTabKind {
  return typeof value === "string" && (AUDIT_KINDS as readonly string[]).includes(value);
}

function asKind(kind: string): AuditKind {
  return isAuditTabKind(kind) ? kind : "other";
}

/** Tab / menu label of a kind: "money_lost" → "Money lost"; unknown → "Other". */
export function kindLabel(kind: string): string {
  return KIND_LABELS[asKind(kind)];
}

/** Class names of a kind chip: "act-chip act-k-lost". */
export function kindChipClass(kind: string): string {
  return `act-chip act-k-${KIND_TONES[asKind(kind)]}`;
}

// ---- Row shapes -------------------------------------------------------------------------

export type AuditUserRef = { id: string; name: string; role: string } | null;

/** Signed decimal strings; `delta` < 0 is money lost, > 0 money in. */
export type AuditMoney = { delta: string; before: string | null; after: string | null };

export type AuditDetail = { label: string; value: string };

/** Fields every viewer row carries (shop viewer and Superadmin). */
export type AuditPlainRow = {
  id: string;
  created_at: string;
  kind: string;
  label: string;
  who: string;
  text: string;
  note: string;
  money: AuditMoney | null;
  details: AuditDetail[];
  needs_look: string;
  actor: AuditUserRef;
  approver: AuditUserRef;
};

/** `GET /audit/logs/` row: the plain row plus the stored ids (the page no longer shows them). */
export type ShopAuditRow = AuditPlainRow & {
  action: string;
  object_type: string;
  object_id: string;
  request_id: string;
  payload: Record<string, unknown>;
};

export type AuditTechnical = {
  action: string;
  object_type: string;
  object_id: string;
  request_id: string;
  payload: Record<string, unknown>;
};

/**
 * `shop` of a Superadmin row; null for platform rows. A deleted shop (`tenant.delete` rows) has
 * its name / slug from the payload and null currency and log switch.
 */
export type ActivityShop = {
  /** null on rows of a deleted shop. */
  id: string | null;
  name: string;
  slug: string;
  currency_code: string | null;
  audit_visible: boolean | null;
  /** IANA timezone, e.g. "Asia/Kolkata"; null for a deleted shop. */
  timezone?: string | null;
};

/** "log off" tag: only when the shop's Audit log is known to be off. */
export function isShopLogOff(shop: ActivityShop | null | undefined): boolean {
  return shop?.audit_visible === false;
}

/** `GET /ops/activity/` row. */
export type OpsActivityRow = AuditPlainRow & {
  shop: ActivityShop | null;
  technical: AuditTechnical;
};

/** `meta.counts`: rows per kind for the same dates and staff (ignores the kind filter). */
export type AuditCounts = Partial<Record<"all" | AuditTabKind, number>>;

/** Read `meta.counts` defensively (missing / non-numeric → left out). */
export function auditCounts(value: unknown): AuditCounts {
  if (!value || typeof value !== "object") return {};
  const out: AuditCounts = {};
  for (const key of ["all", ...AUDIT_KINDS] as const) {
    const n = Number((value as Record<string, unknown>)[key]);
    if (Number.isFinite(n)) out[key] = n;
  }
  return out;
}

// ---- Money tokens -----------------------------------------------------------------------

const MONEY_TOKEN = /\{m:(-?\d+(?:\.\d+)?)\}/g;

export type TextPart = { type: "text"; text: string } | { type: "money"; text: string; amount: string };

/** Money as the design shows it: whole amounts without decimals ("₹1,280"), else "₹82.50". */
export function formatAuditMoney(amount: string | number | null | undefined, currency: string): string {
  return formatMenuMoney(amount, currency);
}

/** Split a server sentence into text and formatted money parts (money can then be bold). */
export function splitMoneyTokens(text: string, currency: string): TextPart[] {
  const parts: TextPart[] = [];
  let last = 0;
  for (const m of (text || "").matchAll(MONEY_TOKEN)) {
    const at = m.index ?? 0;
    if (at > last) parts.push({ type: "text", text: text.slice(last, at) });
    parts.push({ type: "money", text: formatAuditMoney(m[1], currency), amount: m[1] });
    last = at + m[0].length;
  }
  if (last < (text || "").length) parts.push({ type: "text", text: text.slice(last) });
  return parts;
}

/** "{m:500.00} → {m:260.00}" → "₹500 → ₹260" with the shop's currency. */
export function formatMoneyTokens(text: string, currency: string): string {
  return splitMoneyTokens(text, currency)
    .map((p) => p.text)
    .join("");
}

export type MoneyTone = "minus" | "plus" | "zero";

export function moneyTone(delta: string | number | null | undefined): MoneyTone {
  const units = moneyUnits(delta);
  return units < 0 ? "minus" : units > 0 ? "plus" : "zero";
}

/** "-240.00" → "−₹240", "1640.00" → "+₹1,640" (a real minus sign, like the design). */
export function formatSignedMoney(delta: string | number | null | undefined, currency: string): string {
  const units = moneyUnits(delta);
  const abs = formatAuditMoney(Math.abs(units) / 10_000, currency);
  return units < 0 ? `−${abs}` : units > 0 ? `+${abs}` : abs;
}

/** "₹500 → ₹260" under the delta; "" when the row has no before/after. */
export function moneyBeforeAfter(money: AuditMoney | null, currency: string): string {
  if (!money || money.before == null || money.after == null) return "";
  return `${formatAuditMoney(money.before, currency)} → ${formatAuditMoney(money.after, currency)}`;
}

/**
 * The opened row's "Bill total ₹500 → ₹260  −₹240": a detail whose value is exactly the row's
 * money before → after also shows the signed delta. Null for every other detail.
 */
export function detailMoneyDelta(detail: AuditDetail, money: AuditMoney | null): string | null {
  if (!money || money.before == null || money.after == null) return null;
  const amounts = [...(detail.value || "").matchAll(MONEY_TOKEN)].map((m) => moneyUnits(m[1]));
  if (amounts.length !== 2) return null;
  if (amounts[0] !== moneyUnits(money.before) || amounts[1] !== moneyUnits(money.after)) return null;
  return money.delta;
}

// ---- Who / time -------------------------------------------------------------------------

/** MeelMate staff acting in a shop show as "MeelMate" (no per-shop staff filter for them). */
export const MEELMATE_WHO = "MeelMate";

/** "<who>'s activity" can filter by this row's person. */
export function canFilterByWho(row: Pick<AuditPlainRow, "actor" | "who">): boolean {
  return !!row.actor?.id && !!row.who && row.who !== MEELMATE_WHO;
}

export function whoActivityLabel(who: string): string {
  return `${who}’s activity`;
}

const timeFormats = new Map<string, Intl.DateTimeFormat>();

function formatterFor(kind: "time" | "day", timeZone: string | undefined): Intl.DateTimeFormat {
  const key = `${kind}|${timeZone ?? ""}`;
  let fmt = timeFormats.get(key);
  if (!fmt) {
    const opts: Intl.DateTimeFormatOptions =
      kind === "time"
        ? { hour: "numeric", minute: "2-digit", hour12: true }
        : { day: "numeric", month: "short" };
    try {
      fmt = new Intl.DateTimeFormat("en-IN", { ...opts, timeZone });
    } catch {
      fmt = new Intl.DateTimeFormat("en-IN", opts);
    }
    timeFormats.set(key, fmt);
  }
  return fmt;
}

/** "10:42 pm" (12-hour, in the given timezone). */
export function rowTime(iso: string, timeZone?: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : formatterFor("time", timeZone).format(d);
}

/** "30 Oct" — shown under the time when the dates cover more than one day. */
export function rowDay(iso: string, timeZone?: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : formatterFor("day", timeZone).format(d);
}

/** True when the filter is one calendar day (rows then show the time only). */
export function isSingleDay(from: string, to: string): boolean {
  return !!from && from === to;
}

/** "Page 2 of 5 · 212 entries". */
export function pagingText(page: number, pages: number, total: number): string {
  return `Page ${page} of ${pages} · ${total} ${total === 1 ? "entry" : "entries"}`;
}

export function pageCount(total: number, pageSize: number): number {
  return Math.max(1, Math.ceil((Number(total) || 0) / Math.max(1, pageSize)));
}
