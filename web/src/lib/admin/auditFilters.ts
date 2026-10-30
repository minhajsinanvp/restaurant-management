/**
 * Admin → Audit log filters carried in the link (docs/v2/types/audit.md § Viewer, § Shop viewer
 * additions): `?from=&to=&kind=&actor=`. Old links still work: `?group=voids` (the dashboard
 * "Voids today" tile, `voidsAuditHref`) opens the Voids choice, `?action=<code>` keeps that
 * one action.
 */

import { isAuditTabKind, type AuditTabKind } from "./auditRows";

/** The Kind menu's "Voids (every kind)" choice (sent as `group=voids`). */
export const VOIDS_KIND = "voids";

export type AuditKindFilter = "" | typeof VOIDS_KIND | AuditTabKind;

export type AuditFilters = {
  from: string;
  to: string;
  kind: AuditKindFilter;
  /** An exact action / family from an old link; "" once a Kind is picked. */
  action: string;
  actor: string;
};

const YMD = /^\d{4}-\d{2}-\d{2}$/;

export function auditFiltersFromSearch(search: string): AuditFilters {
  const q = new URLSearchParams(search);
  const ymd = (key: string) => {
    const v = q.get(key) ?? "";
    return YMD.test(v) ? v : "";
  };
  const group = (q.get("group") ?? "").trim();
  const kind = (q.get("kind") ?? "").trim();
  let pickedKind: AuditKindFilter = "";
  if (group === VOIDS_KIND || kind === VOIDS_KIND) pickedKind = VOIDS_KIND;
  else if (isAuditTabKind(kind)) pickedKind = kind;
  return {
    from: ymd("from"),
    to: ymd("to"),
    kind: pickedKind,
    // A kind (or the Voids group) wins over a plain action: the menu shows one choice.
    action: pickedKind ? "" : (q.get("action") ?? "").trim(),
    actor: (q.get("actor") ?? "").trim(),
  };
}

/** The API query for the Kind menu: `group=voids`, `kind=<kind>` or an old link's `action=`. */
export function auditKindParams(f: Pick<AuditFilters, "kind" | "action">): [string, string][] {
  if (f.kind === VOIDS_KIND) return [["group", VOIDS_KIND]];
  if (f.kind) return [["kind", f.kind]];
  if (f.action) return [["action", f.action]];
  return [];
}

/** "order.line.void" → "Order line void" (an old link's action, named in the Kind menu). */
export function actionWords(action: string): string {
  const words = action.replace(/[._]/g, " ").trim();
  return words ? `${words.charAt(0).toUpperCase()}${words.slice(1)}` : "";
}

export function voidsAuditHref(from: string, to: string): string {
  return `/admin/audit?${new URLSearchParams({ group: "voids", from, to })}`;
}
