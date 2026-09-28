"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminShell } from "@/components/admin/AdminShell";
import {
  PrintAgentRow,
} from "@/components/admin/PrintAgentBadge";
import { api, ApiError } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";

type PrintJobRow = {
  id: string;
  kind: "bill" | "kot" | string;
  status: string;
  payload: {
    order_number?: string;
    table_label?: string;
    invoice_number?: string;
  };
  error_message: string;
  device_label: string;
  printed_at: string | null;
  queued_at: string;
  created_at: string;
};

type PrintSettings = {
  print_job_timeout_seconds: number;
};

function format12h(iso: string | null): string {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString(undefined, {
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

function jobLabel(job: PrintJobRow): string {
  const p = job.payload || {};
  const num = p.order_number || p.invoice_number || job.id.slice(0, 8);
  const table = p.table_label ? ` · ${p.table_label}` : "";
  return `${job.kind.toUpperCase()} ${num}${table}`;
}

export default function PrinterPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [agents, setAgents] = useState<PrintAgentRow[] | null>(null);
  const [failed, setFailed] = useState<PrintJobRow[]>([]);
  const [printed, setPrinted] = useState<PrintJobRow[]>([]);
  const [settings, setSettings] = useState<PrintSettings | null>(null);
  const [timeoutDraft, setTimeoutDraft] = useState("15");
  const [selected, setSelected] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<"failed" | "printed">("failed");

  const load = useCallback(async () => {
    try {
      const [agentRows, failedRows, printedRows, prefs] = await Promise.all([
        api<PrintAgentRow[]>("/print-jobs/agents/"),
        api<PrintJobRow[]>("/print-jobs/?status=failed&limit=50"),
        api<PrintJobRow[]>("/print-jobs/?status=printed&limit=50"),
        api<PrintSettings>("/print-jobs/settings/"),
      ]);
      setAgents(agentRows);
      setFailed(failedRows);
      setPrinted(printedRows);
      setSettings(prefs);
      setTimeoutDraft(String(prefs.print_job_timeout_seconds));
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

  const selectedIds = useMemo(
    () => Object.keys(selected).filter((id) => selected[id]),
    [selected],
  );

  async function saveTimeout() {
    setBusy(true);
    try {
      const prefs = await api<PrintSettings>("/print-jobs/settings/", {
        method: "PATCH",
        body: { print_job_timeout_seconds: Number(timeoutDraft) },
      });
      setSettings(prefs);
      setTimeoutDraft(String(prefs.print_job_timeout_seconds));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Save failed");
    } finally {
      setBusy(false);
    }
  }

  async function retryOne(id: string) {
    setBusy(true);
    try {
      await api(`/print-jobs/${id}/retry/`, { method: "POST", body: {} });
      setSelected((s) => ({ ...s, [id]: false }));
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Retry failed");
    } finally {
      setBusy(false);
    }
  }

  async function retryBulk(allFailed: boolean) {
    setBusy(true);
    try {
      await api("/print-jobs/retry/", {
        method: "POST",
        body: allFailed ? {} : { ids: selectedIds },
      });
      setSelected({});
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Bulk retry failed");
    } finally {
      setBusy(false);
    }
  }

  const onlineCount = (agents || []).filter((a) => a.is_online).length;
  const rows = tab === "failed" ? failed : printed;

  return (
    <AdminShell>

      <p className="muted">
        Agent status, failed / completed slips, and how long a job waits before
        it times out (so coming back online does not dump old tickets).
      </p>
      {error ? <div className="error">{error}</div> : null}

      <section className="panel" style={{ marginTop: "1rem" }}>
        <h2 style={{ marginTop: 0 }}>
          {!agents
            ? "…"
            : onlineCount > 0
              ? `Live · ${onlineCount} agent${onlineCount === 1 ? "" : "s"}`
              : "Offline"}
        </h2>
        {!agents ? (
          <p className="muted">Loading…</p>
        ) : agents.length === 0 ? (
          <AdminEmptyState
            icon="settings"
            title="No print agent yet"
            description="Install the MeelMate print agent on a cafe Mac so bills and KOTs can print."
          />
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
                  Last seen {format12h(a.last_seen)}
                  {a.os_name ? ` · ${a.os_name}` : ""}
                  {a.agent_version ? ` · v${a.agent_version}` : ""}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel" style={{ marginTop: "1rem" }}>
        <h2 style={{ marginTop: 0 }}>Print timeout</h2>
        <p className="muted" style={{ marginTop: 0 }}>
          If the Mac agent does not print within this many seconds, the job
          fails and will not auto-print when the printer comes back. Retry from
          Failed below. Default 15 (min 5, max 600).
        </p>
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "center" }}>
          <input
            type="number"
            min={5}
            max={600}
            value={timeoutDraft}
            onChange={(e) => setTimeoutDraft(e.target.value)}
            style={{ width: "6rem" }}
          />
          <span className="muted">seconds</span>
          <AdminAction
            type="button"
            className="btn btn-primary"
            disabled={busy}
            onClick={() => void saveTimeout()}
            icon="save"
            label="Save"
          />
          {settings ? (
            <span className="muted">Current: {settings.print_job_timeout_seconds}s</span>
          ) : null}
        </div>
      </section>

      <section className="panel" style={{ marginTop: "1rem" }}>
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.75rem" }}>
          <AdminAction
            type="button"
            className={tab === "failed" ? "btn btn-primary" : "btn btn-ghost"}
            onClick={() => setTab("failed")}
            icon="warning"
            label={`Failed (${failed.length})`}
            showLabel
          />
          <AdminAction
            type="button"
            className={tab === "printed" ? "btn btn-primary" : "btn btn-ghost"}
            onClick={() => setTab("printed")}
            icon="check"
            label={`Completed (${printed.length})`}
            showLabel
          />
        </div>

        {tab === "failed" ? (
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.75rem" }}>
            <AdminAction
              type="button"
              className="btn btn-primary"
              disabled={busy || selectedIds.length === 0}
              onClick={() => void retryBulk(false)}
              icon="refresh"
              label={`Retry selected (${selectedIds.length})`}
            />
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={busy || failed.length === 0}
              onClick={() => void retryBulk(true)}
              icon="refresh"
              label="Retry all failed"
            />
          </div>
        ) : null}

        {rows.length === 0 ? (
          <AdminEmptyState
            icon="download"
            title={`No ${tab} jobs`}
            description="Print jobs from POS and KDS show up here once tickets are sent."
          />
        ) : (
          <ul className="lines">
            {rows.map((job) => (
              <li
                key={job.id}
                style={{
                  flexDirection: "column",
                  alignItems: "stretch",
                  gap: "0.25rem",
                }}
              >
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    gap: "0.75rem",
                    flexWrap: "wrap",
                    alignItems: "center",
                  }}
                >
                  <label style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                    {tab === "failed" ? (
                      <input
                        type="checkbox"
                        checked={Boolean(selected[job.id])}
                        onChange={(e) =>
                          setSelected((s) => ({ ...s, [job.id]: e.target.checked }))
                        }
                      />
                    ) : null}
                    <strong>{jobLabel(job)}</strong>
                  </label>
                  {tab === "failed" ? (
                    <AdminAction
                      type="button"
                      className="btn btn-ghost"
                      disabled={busy}
                      onClick={() => void retryOne(job.id)}
                      icon="refresh"
                      label="Retry"
                    />
                  ) : null}
                </div>
                <span className="muted" style={{ fontSize: "0.85rem" }}>
                  Queued {format12h(job.queued_at)}
                  {job.printed_at ? ` · Printed ${format12h(job.printed_at)}` : ""}
                  {job.device_label ? ` · ${job.device_label}` : ""}
                </span>
                {job.error_message ? (
                  <span className="muted" style={{ fontSize: "0.85rem" }}>
                    {job.error_message}
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>
    </AdminShell>
  );
}
