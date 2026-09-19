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
    return d.toLocaleString();
  } catch {
    return iso;
  }
}

export default function PrinterPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [agents, setAgents] = useState<PrintAgentRow[] | null>(null);
  const [shopToken, setShopToken] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tokenBusy, setTokenBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  const loadAgents = useCallback(async () => {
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

  const loadToken = useCallback(async () => {
    try {
      const data = await api<{ token: string }>("/print-jobs/agent/token/");
      setShopToken(data.token);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Token load failed");
    }
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void loadAgents();
    void loadToken();
    const id = window.setInterval(() => void loadAgents(), 10000);
    return () => window.clearInterval(id);
  }, [loadAgents, loadToken, router, session.ready, session.token]);

  async function copyToken() {
    if (!shopToken) return;
    try {
      await navigator.clipboard.writeText(shopToken);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setError("Could not copy token");
    }
  }

  async function rotateToken() {
    if (
      !window.confirm(
        "Rotate the shop print token? The cafe Mac config.yaml must be updated, or printing stops until you do.",
      )
    ) {
      return;
    }
    setTokenBusy(true);
    try {
      const data = await api<{ token: string }>("/print-jobs/agent/token/", {
        method: "POST",
      });
      setShopToken(data.token);
      setCopied(false);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Rotate failed");
    } finally {
      setTokenBusy(false);
    }
  }

  const onlineCount = (agents || []).filter((a) => a.is_online).length;

  return (
    <AdminShell>
      <h1>Printer</h1>
      <p className="muted">
        Cafe Mac print agent status. Live means a heartbeat arrived in the last
        ~45 seconds.
      </p>
      {error ? <div className="error">{error}</div> : null}

      <section className="panel" style={{ marginTop: "1rem" }}>
        <h2 style={{ marginTop: 0 }}>Shop print token</h2>
        <p className="muted" style={{ marginTop: 0 }}>
          Put this in the Mac agent <code>config.yaml</code> as{" "}
          <code>token</code>. It does not change when staff change passwords.
          Rotate only if the token was leaked.
        </p>
        {shopToken ? (
          <p
            style={{
              fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
              fontSize: "0.85rem",
              wordBreak: "break-all",
              margin: "0.75rem 0",
            }}
          >
            {shopToken}
          </p>
        ) : (
          <p className="muted">Loading token…</p>
        )}
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
          <button type="button" onClick={() => void copyToken()} disabled={!shopToken}>
            {copied ? "Copied" : "Copy"}
          </button>
          <button
            type="button"
            onClick={() => void rotateToken()}
            disabled={tokenBusy || !shopToken}
          >
            {tokenBusy ? "Rotating…" : "Rotate"}
          </button>
        </div>
      </section>

      {!agents ? (
        <p className="muted">Loading agents…</p>
      ) : (
        <section className="panel" style={{ marginTop: "1rem" }}>
          <h2 style={{ marginTop: 0 }}>
            {onlineCount > 0
              ? `Live · ${onlineCount} agent${onlineCount === 1 ? "" : "s"}`
              : "Offline"}
          </h2>
          {agents.length === 0 ? (
            <p className="muted">
              No agent has checked in yet. On the cafe Mac: paste the shop token
              into config → open MeelMate Print → Test Print → Start.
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
            Updates every 10 seconds. Agent id comes from the Mac config
            (usually cafe-main).
          </p>
        </section>
      )}
    </AdminShell>
  );
}
