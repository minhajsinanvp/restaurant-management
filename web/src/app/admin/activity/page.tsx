"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";
import { useIntervalPoll } from "@/lib/useIntervalPoll";

type AuditRow = {
  id: string;
  action: string;
  message: string;
  resource_type: string;
  resource_id: string;
  metadata: Record<string, unknown>;
  ip_address: string | null;
  created_at: string;
  user_name: string | null;
  user_username: string | null;
};

const FILTERS = [
  { label: "All", value: "" },
  { label: "Orders", value: "order." },
  { label: "Billing", value: "billing." },
  { label: "Auth", value: "auth." },
  { label: "Staff", value: "staff." },
  { label: "Settings", value: "settings." },
];

function fmtWhen(iso: string) {
  return new Date(iso).toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
  });
}

export default function ActivityPage() {
  const [logs, setLogs] = useState<AuditRow[]>([]);
  const [filter, setFilter] = useState("");

  const load = useCallback(async () => {
    const q = filter ? `?action=${encodeURIComponent(filter)}` : "";
    const data = await apiFetch<Paginated<AuditRow> | AuditRow[]>(`/audit-logs/${q}`);
    setLogs(unwrapList(data));
  }, [filter]);

  useEffect(() => {
    load().catch(() => setLogs([]));
  }, [load]);
  useIntervalPoll(load, 15000);

  const rows = useMemo(() => logs, [logs]);

  return (
    <AdminGuard>
      <div className="page-head">
        <div>
          <h1>Activity</h1>
          <p>Major actions with login who did them — orders, bills, voids, settings.</p>
        </div>
      </div>

      <div className="audit-log-toolbar" style={{ marginBottom: 12 }}>
        <span className="audit-log-count">{rows.length} events</span>
        <div className="audit-log-filters" role="tablist">
          {FILTERS.map((f) => (
            <button
              key={f.label}
              type="button"
              className={`chip${filter === f.value ? " is-active" : ""}`}
              onClick={() => setFilter(f.value)}
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Time</th>
              <th>Action</th>
              <th>Who</th>
              <th>Message</th>
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td colSpan={4} className="meta-line">
                  No activity yet.
                </td>
              </tr>
            ) : (
              rows.map((log) => (
                <tr key={log.id}>
                  <td>{fmtWhen(log.created_at)}</td>
                  <td>
                    <span className="badge">{log.action}</span>
                  </td>
                  <td>
                    {log.user_username || log.user_name || "—"}
                    {log.user_name && log.user_username ? (
                      <span className="meta-line" style={{ display: "block" }}>
                        {log.user_name}
                      </span>
                    ) : null}
                  </td>
                  <td>{log.message}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </AdminGuard>
  );
}
