"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminShell } from "@/components/admin/AdminShell";
import {
  PrintAgentRow,
} from "@/components/admin/PrintAgentBadge";
import { api, ApiError } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";

function formatSeen(iso: string | null): string {
  if (!iso) return "never";
  try {
    const d = new Date(iso);
    return d.toLocaleString(undefined, {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "numeric",
      minute: "2-digit",
      second: "2-digit",
      hour12: true,
    });
  } catch {
    return iso;
  }
}

export default function PrinterPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [agents, setAgents] = useState<PrintAgentRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const data = await api<PrintAgentRow[]>("/print-jobs/agents/");
      setAgents(data);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
    const id = window.setInterval(() => void load(), 10000);
    return () => window.clearInterval(id);
  }, [load, router, session.ready, session.token]);

  const onlineCount = (agents || []).filter((a) => a.is_online).length;

  return (
    <AdminShell>
      <h1>Printer</h1>
      <p className="muted">
        Cafe Mac print agent status. Live means a heartbeat arrived in the last
        ~45 seconds. Print tokens are managed by MeelMate ops (superadmin), not
        here.
      </p>
      {error ? <div className="error">{error}</div> : null}

      {!agents ? (
        <p className="muted">Loading…</p>
      ) : (
        <section className="panel" style={{ marginTop: "1rem" }}>
          <h2 style={{ marginTop: 0 }}>
            {onlineCount > 0
              ? `Live · ${onlineCount} agent${onlineCount === 1 ? "" : "s"}`
              : "Offline"}
          </h2>
          {agents.length === 0 ? (
            <p className="muted">
              No agent has checked in yet. Ask MeelMate to configure the cafe
              Mac print agent, then open MeelMate Print → Test Print → Start.
            </p>
          ) : (
            <ul className="lines" style={{ marginTop: "0.75rem" }}>
              {agents.map((a) => (
                <li
                  key={a.id}
                  style={{
                    flexDirection: "column",
                    alignItems: "stretch",
                    gap: "0.2rem",
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      gap: "0.75rem",
                      flexWrap: "wrap",
                    }}
                  >
                    <strong>
                      {a.is_online ? "● Live" : "○ Offline"} · {a.agent_id}
                    </strong>
                    <span className="muted" style={{ fontSize: "0.9rem" }}>
                      {a.transport || "—"}
                      {a.device_label ? ` · ${a.device_label}` : ""}
                    </span>
                  </div>
                  <span className="muted" style={{ fontSize: "0.85rem" }}>
                    Last seen {formatSeen(a.last_seen)}
                    {a.os_name ? ` · ${a.os_name}` : ""}
                    {a.agent_version ? ` · v${a.agent_version}` : ""}
                  </span>
                </li>
              ))}
            </ul>
          )}
          <p className="muted" style={{ marginTop: "1rem", marginBottom: 0 }}>
            Updates every 10 seconds.
          </p>
        </section>
      )}
    </AdminShell>
  );
}
