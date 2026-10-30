/**
 * Superadmin → Activity (docs/v2/types/audit.md § Superadmin Activity): every shop's log as
 * plain rows, also for shops whose Audit log is off. Filters live in the link
 * (`?shop=&from=&to=&kind=&actor=`) so a refresh or a shared link opens the same view.
 */

import {
  auditCounts,
  isAuditTabKind,
  type AuditCounts,
  type AuditTabKind,
  type OpsActivityRow,
} from "./auditRows";

/** The API's default timezone: rows without a shop (platform, deleted shop) show in it. */
export const ACTIVITY_TIME_ZONE = "Asia/Kolkata";

/** A row's times in its own shop's timezone. */
export function rowTimeZone(row: OpsActivityRow): string {
  return row.shop?.timezone || ACTIVITY_TIME_ZONE;
}
export const ACTIVITY_PAGE_SIZE = 50;

export type ActivityFilters = {
  shop: string;
  from: string;
  to: string;
  /** "" = All (every kind except Orders & KOT). */
  kind: AuditTabKind | "";
  /** A staff member of `shop` (needs a shop). */
  actor: string;
};

export type ActivityShopOption = { id: string; name: string; slug: string; audit_visible: boolean };
export type ActivityStaffOption = { id: string; name: string; role: string };

export type ActivityMeta = {
  page: number;
  pageSize: number;
  total: number;
  counts: AuditCounts;
  needsLook: { count: number; rows: OpsActivityRow[] };
  shops: ActivityShopOption[];
  staff: ActivityStaffOption[];
};

const YMD = /^\d{4}-\d{2}-\d{2}$/;

/** Filters from `location.search`; no dates = `today` (the API's default too). */
export function activityFiltersFromSearch(search: string, today: string): ActivityFilters {
  const q = new URLSearchParams(search);
  const ymd = (key: string) => {
    const v = (q.get(key) ?? "").trim();
    return YMD.test(v) ? v : "";
  };
  let from = ymd("from");
  let to = ymd("to");
  if (!from && !to) {
    from = today;
    to = today;
  } else if (!to) {
    to = from > today ? from : today;
  } else if (!from) {
    from = to;
  }
  if (from > to) [from, to] = [to, from];
  const shop = (q.get("shop") ?? "").trim();
  const kind = (q.get("kind") ?? "").trim();
  return {
    shop,
    from,
    to,
    kind: isAuditTabKind(kind) ? kind : "",
    actor: shop ? (q.get("actor") ?? "").trim() : "",
  };
}

/** The page link for these filters ("" when everything is the default: all shops, today). */
export function activitySearch(f: ActivityFilters, today: string): string {
  const q = new URLSearchParams();
  if (f.shop) q.set("shop", f.shop);
  if (!(f.from === today && f.to === today)) {
    if (f.from) q.set("from", f.from);
    if (f.to) q.set("to", f.to);
  }
  if (f.kind) q.set("kind", f.kind);
  if (f.shop && f.actor) q.set("actor", f.actor);
  const s = q.toString();
  return s ? `?${s}` : "";
}

/** `GET /ops/activity/?…` query (dates always sent, so the list never drifts at midnight). */
export function activityApiQuery(f: ActivityFilters, page: number, pageSize = ACTIVITY_PAGE_SIZE): string {
  const q = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  if (f.shop) q.set("shop", f.shop);
  if (f.from) q.set("from", f.from);
  if (f.to) q.set("to", f.to);
  if (f.kind) q.set("kind", f.kind);
  if (f.shop && f.actor) q.set("actor", f.actor);
  return q.toString();
}

/** Superadmin → Shops → a shop links here. */
export function shopActivityHref(shopId: string): string {
  return `/superadmin/activity?${new URLSearchParams({ shop: shopId })}`;
}

function num(value: unknown, fallback = 0): number {
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
}

function list<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

/** Read the envelope `meta` defensively (a missing part never breaks the page). */
export function activityMeta(meta: Record<string, unknown>): ActivityMeta {
  const needs = (meta.needs_look && typeof meta.needs_look === "object" ? meta.needs_look : {}) as Record<
    string,
    unknown
  >;
  const rows = list<OpsActivityRow>(needs.rows);
  return {
    page: num(meta.page, 1),
    pageSize: num(meta.page_size, ACTIVITY_PAGE_SIZE) || ACTIVITY_PAGE_SIZE,
    total: num(meta.total),
    counts: auditCounts(meta.counts),
    needsLook: { count: num(needs.count, rows.length), rows },
    shops: list<ActivityShopOption>(meta.shops),
    staff: list<ActivityStaffOption>(meta.staff),
  };
}

/** "Needs a look today · 4" (or "Needs a look · 4" for other dates). */
export function needsLookHeading(count: number, isToday: boolean): string {
  return `Needs a look${isToday ? " today" : ""} · ${count}`;
}
