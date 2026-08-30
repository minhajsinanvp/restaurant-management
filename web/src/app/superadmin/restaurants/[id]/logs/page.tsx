"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { SuperAdminGuard } from "@/components/superadmin/SuperAdminGuard";
import {
  AuditLogEntry,
  Restaurant,
  superadminFetch,
  unwrapList,
  type Paginated,
} from "@/lib/superadmin-api";

export default function RestaurantLogsPage() {
  const params = useParams();
  const id = params.id as string;
  const [restaurant, setRestaurant] = useState<Restaurant | null>(null);
  const [logs, setLogs] = useState<AuditLogEntry[]>([]);

  useEffect(() => {
    superadminFetch<Restaurant>(`/superadmin/restaurants/${id}/`).then(setRestaurant);
    superadminFetch<Paginated<AuditLogEntry> | AuditLogEntry[]>(
      `/superadmin/restaurants/${id}/logs/`,
    ).then((data) => setLogs(unwrapList(data)));
  }, [id]);

  return (
    <SuperAdminGuard>
      <div className="page-head page-head-compact">
        {restaurant ? (
          <p className="page-lede">
            Audit trail for <strong>{restaurant.name}</strong>
            <span className="mono"> · {restaurant.slug}</span>
          </p>
        ) : (
          <p className="page-lede">Loading audit logs…</p>
        )}
      </div>
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Time</th>
              <th>Action</th>
              <th>Message</th>
              <th>User</th>
              <th>IP</th>
            </tr>
          </thead>
          <tbody>
            {logs.length === 0 ? (
              <tr><td colSpan={5}>No logs yet for this account.</td></tr>
            ) : (
              logs.map((log) => (
                <tr key={log.id}>
                  <td>
                    {new Date(log.created_at).toLocaleString("en-IN", {
                      day: "numeric", month: "short", hour: "numeric", minute: "2-digit",
                    })}
                  </td>
                  <td><span className="badge">{log.action}</span></td>
                  <td>{log.message}</td>
                  <td>{log.user_username ?? "—"}</td>
                  <td className="mono">{log.ip_address ?? "—"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </SuperAdminGuard>
  );
}
