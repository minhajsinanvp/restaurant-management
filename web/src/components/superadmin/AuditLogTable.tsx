"use client";

import { useMemo, useState } from "react";
import { AuditLogEntry } from "@/lib/superadmin-api";

const ACTION_GROUPS = [
  { label: "All", value: "" },
  { label: "Auth", value: "auth." },
  { label: "Orders", value: "order." },
  { label: "Billing", value: "billing." },
  { label: "Auth", value: "auth." },
  { label: "Menu", value: "menuitem." },
  { label: "Categories", value: "category." },
  { label: "Tables", value: "diningtable." },
  { label: "Floor", value: "floor" },
  { label: "Staff", value: "staff." },
  { label: "Printers", value: "printer." },
  { label: "Settings", value: "settings." },
  { label: "Restaurant", value: "restaurant." },
];

function fmtWhen(iso: string) {
  return new Date(iso).toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
  });
}

function actionBadgeClass(action: string) {
  if (action.startsWith("auth.")) {
    return action.includes("failed") ? "badge badge-bad" : "badge badge-info";
  }
  if (action.startsWith("order.") || action.startsWith("billing.")) return "badge badge-ok";
  if (action.includes("deleted") || action.includes("deactivated") || action.includes("suspended")) {
    return "badge badge-bad";
  }
  if (action.includes("created") || action.includes("activated")) return "badge badge-ok";
  return "badge";
}

type Props = {
  logs: AuditLogEntry[];
  showAccount?: boolean;
  emptyMessage?: string;
};

export function AuditLogTable({ logs, showAccount = false, emptyMessage = "No logs yet." }: Props) {
  const [filter, setFilter] = useState("");

  const filtered = useMemo(() => {
    if (!filter) return logs;
    return logs.filter((log) => log.action.startsWith(filter));
  }, [logs, filter]);

  return (
    <>
      <div className="audit-log-toolbar">
        <span className="audit-log-count">
          {filtered.length} log{filtered.length === 1 ? "" : "s"}
          {filter ? ` · filtered` : ""}
        </span>
        <div className="audit-log-filters" role="tablist" aria-label="Filter logs by type">
          {ACTION_GROUPS.map((group) => (
            <button
              key={group.label}
              type="button"
              role="tab"
              aria-selected={filter === group.value}
              className={`chip${filter === group.value ? " is-active" : ""}`}
              onClick={() => setFilter(group.value)}
            >
              {group.label}
            </button>
          ))}
        </div>
      </div>
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Time</th>
              {showAccount ? <th>Account</th> : null}
              <th>Action</th>
              <th>Message</th>
              <th>Resource</th>
              <th>User</th>
              <th>IP</th>
            </tr>
          </thead>
          <tbody>
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={showAccount ? 7 : 6}>{emptyMessage}</td>
              </tr>
            ) : (
              filtered.map((log) => (
                <tr key={log.id}>
                  <td>{fmtWhen(log.created_at)}</td>
                  {showAccount ? <td>{log.tenant_name ?? "Platform"}</td> : null}
                  <td><span className={actionBadgeClass(log.action)}>{log.action}</span></td>
                  <td>{log.message}</td>
                  <td className="mono">
                    {log.resource_type
                      ? `${log.resource_type}${log.resource_id ? ` · ${String(log.resource_id).slice(0, 8)}` : ""}`
                      : "—"}
                  </td>
                  <td>{log.user_username ?? "—"}</td>
                  <td className="mono">{log.ip_address ?? "—"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
