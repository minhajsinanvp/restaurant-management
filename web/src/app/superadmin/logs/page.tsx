"use client";

import { useEffect, useState } from "react";
import { SuperAdminGuard } from "@/components/superadmin/SuperAdminGuard";
import {
  AuditLogEntry,
  superadminFetch,
  unwrapList,
  type Paginated,
} from "@/lib/superadmin-api";

export default function AllLogsPage() {
  const [logs, setLogs] = useState<AuditLogEntry[]>([]);

  useEffect(() => {
    superadminFetch<Paginated<AuditLogEntry> | AuditLogEntry[]>(
      "/superadmin/logs/",
    ).then((data) => setLogs(unwrapList(data)));
  }, []);

  return (
    <SuperAdminGuard>
      <div className="page-head page-head-compact">
        <p className="page-lede">Activity across every account on the platform.</p>
      </div>
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Time</th>
              <th>Account</th>
              <th>Action</th>
              <th>Message</th>
              <th>User</th>
            </tr>
          </thead>
          <tbody>
            {logs.map((log) => (
              <tr key={log.id}>
                <td>
                  {new Date(log.created_at).toLocaleString("en-IN", {
                    day: "numeric", month: "short", hour: "numeric", minute: "2-digit",
                  })}
                </td>
                <td>{log.tenant_name ?? "Platform"}</td>
                <td><span className="badge">{log.action}</span></td>
                <td>{log.message}</td>
                <td>{log.user_username ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </SuperAdminGuard>
  );
}
