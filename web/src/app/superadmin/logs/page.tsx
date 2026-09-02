"use client";

import { useEffect, useState } from "react";
import { AuditLogTable } from "@/components/superadmin/AuditLogTable";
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
      <AuditLogTable logs={logs} showAccount emptyMessage="No platform logs yet." />
    </SuperAdminGuard>
  );
}
