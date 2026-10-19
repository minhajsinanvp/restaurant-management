"use client";

import { AdminActionLink } from "./AdminAction";
import { useCallback, useEffect, useState } from "react";
import { usePathname } from "next/navigation";

import { api, ApiError } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";

type LowStockSummary = {
  count: number;
  sample_names: string[];
};

export function LowStockBanner() {
  const session = useAdminSession();
  const pathname = usePathname();
  const [summary, setSummary] = useState<LowStockSummary | null>(null);

  const load = useCallback(async () => {
    if (!session.token) {
      setSummary(null);
      return;
    }
    try {
      const data = await api<LowStockSummary>("/inventory/low-stock/summary/");
      setSummary(data);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setSummary(null);
        return;
      }
      /* non-blocking — banner is best-effort */
    }
  }, [session.token]);

  // The shell stays mounted across pages, so re-check on each navigation
  // (e.g. after receiving stock) — the last summary stays until the new one lands.
  useEffect(() => {
    if (!session.ready) return;
    void load();
  }, [load, session.ready, pathname]);

  if (!summary || summary.count <= 0) return null;

  const sample =
    summary.sample_names.length > 0
      ? summary.sample_names.join(" · ")
      : "Check inventory";

  return (
    <div className="alert-banner" role="status">
      <div>
        <strong>
          Low stock · {summary.count} item{summary.count === 1 ? "" : "s"}
        </strong>
        <span className="muted"> {sample}</span>
      </div>
      <AdminActionLink
        href="/admin/inventory"
        className="btn btn-ghost"
        icon="warning"
        label="Open inventory"
        showLabel
      />
    </div>
  );
}
