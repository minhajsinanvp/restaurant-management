"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";

export type PrintAgentRow = {
  id: string;
  agent_id: string;
  device_label: string;
  transport: string;
  os_name: string;
  agent_version: string;
  printer_status: string;
  last_seen: string | null;
  is_online: boolean;
};

/** Compact Live / Offline control in Admin topbar (polls agents API). */
export function PrintAgentBadge() {
  const session = useAdminSession();
  const [agents, setAgents] = useState<PrintAgentRow[] | null>(null);

  const load = useCallback(async () => {
    if (!session.token) {
      setAgents(null);
      return;
    }
    try {
      const data = await api<PrintAgentRow[]>("/print-jobs/agents/");
      setAgents(data);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setAgents(null);
        return;
      }
      /* keep last known — badge is best-effort */
    }
  }, [session.token]);

  useEffect(() => {
    if (!session.ready || !session.token) return;
    void load();
    const id = window.setInterval(() => void load(), 15000);
    return () => window.clearInterval(id);
  }, [load, session.ready, session.token]);

  if (!session.ready || !session.token) return null;

  const online = (agents || []).filter((a) => a.is_online);
  const anyOnline = online.length > 0;
  const label = !agents
    ? "Printer…"
    : anyOnline
      ? online.length === 1
        ? `Printer live · ${online[0].agent_id}`
        : `Printer live · ${online.length}`
      : agents.length === 0
        ? "Printer offline"
        : "Printer offline";

  return (
    <Link
      href="/admin/printer"
      className={`print-agent-badge ${anyOnline ? "is-live" : "is-off"}`}
      title="Thermal print agent status"
    >
      <span className="print-agent-dot" aria-hidden />
      {label}
    </Link>
  );
}
