"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { AuditLogTable } from "@/components/superadmin/AuditLogTable";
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
      <AuditLogTable
        logs={logs}
        emptyMessage="No logs yet for this account. Actions like orders, menu edits, billing, and staff changes will appear here."
      />
    </SuperAdminGuard>
  );
}
