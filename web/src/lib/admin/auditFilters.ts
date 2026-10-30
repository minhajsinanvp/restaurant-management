/**
 * Admin → Audit log filters carried in the link (docs/v2/types/audit.md § Viewer):
 * `?from=&to=&action=&group=voids&actor=`. The dashboard "Voids today" tile opens
 * `voidsAuditHref(today, today)`.
 */

export type AuditFilters = { from: string; to: string; action: string; actor: string };

/** Action menu value for a named group (`?group=`), kept apart from real action codes. */
export const GROUP_PREFIX = "group:";
export const VOIDS_GROUP = `${GROUP_PREFIX}voids`;

const YMD = /^\d{4}-\d{2}-\d{2}$/;

export function auditFiltersFromSearch(search: string): AuditFilters {
  const q = new URLSearchParams(search);
  const ymd = (key: string) => {
    const v = q.get(key) ?? "";
    return YMD.test(v) ? v : "";
  };
  const group = q.get("group") ?? "";
  return {
    from: ymd("from"),
    to: ymd("to"),
    // A group wins over a plain action: the menu shows one choice.
    action: group === "voids" ? VOIDS_GROUP : (q.get("action") ?? "").trim(),
    actor: (q.get("actor") ?? "").trim(),
  };
}

/** The API query for the Action menu value: `group=voids` or `action=<code>`. */
export function auditActionParam(action: string): [string, string] | null {
  if (!action) return null;
  if (action.startsWith(GROUP_PREFIX)) return ["group", action.slice(GROUP_PREFIX.length)];
  return ["action", action];
}

export function voidsAuditHref(from: string, to: string): string {
  return `/admin/audit?${new URLSearchParams({ group: "voids", from, to })}`;
}
