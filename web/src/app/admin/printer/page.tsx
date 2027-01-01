"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { PaperUseReport } from "@/components/admin/PaperUseReport";
import { PrinterSetupChecklist } from "@/components/admin/PrinterSetupChecklist";
import { api, ApiError } from "@/lib/admin/api";
import { liveModifierGroups, listModifierGroups } from "@/lib/admin/modifierGroups";
import { useRememberedRefresh } from "@/lib/admin/rememberedGets";
import { formatDateTime } from "@/lib/datetime";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import {
  agentPrinterOnline,
  agentPrinterStatusText,
  agentPrintsText,
  copiesAgentWarning,
  kotGapText,
  copiesSummary,
  modifierAgentWarning,
  type PrintAgent,
  type PrintJobRow,
  type PrintSettings,
  printerDisplayName,
  printJobLabel,
} from "@/lib/printing";
import { paperLine } from "@/lib/printPaper";
import { selfCheckText } from "@/lib/printSetup";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";
import { usePolling } from "@/lib/ui/usePolling";

/**
 * Admin → Printer (read-only since 2026-10-18): the shop's printers with what each prints,
 * then failed / completed slips with Retry. Printer setup is done by MeelMate support in
 * Superadmin (print-jobs.md § Printer map).
 */

const POLL_MS = 10_000;

function format12h(iso: string | null): string {
  return formatDateTime(iso, "—", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    second: "2-digit",
  });
}

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

export default function PrinterPage() {
  const router = useRouter();
  const session = useAdminSession();
  const { confirm, dialog } = useConfirmDialog();
  const signedIn = session.ready && !!session.token;
  const [agents, setAgents] = useState<PrintAgent[] | null>(null);
  const [failed, setFailed] = useState<PrintJobRow[] | null>(null);
  const [printed, setPrinted] = useState<PrintJobRow[]>([]);
  const [settings, setSettings] = useState<PrintSettings | null>(null);
  const [selected, setSelected] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<"failed" | "printed">("failed");
  /** Live modifier groups (for the print app ≥ 0.5.0 warning); 0 until known or if unavailable. */
  const [modifierGroupCount, setModifierGroupCount] = useState(0);

  const load = useCallback(async () => {
    try {
      const [agentRows, failedRows, printedRows, prefs] = await Promise.all([
        api<PrintAgent[]>("/print-jobs/agents/", { remember: true }),
        api<PrintJobRow[]>("/print-jobs/?status=failed&limit=50", { remember: true }),
        api<PrintJobRow[]>("/print-jobs/?status=printed&limit=50", { remember: true }),
        api<PrintSettings>("/print-jobs/settings/", { remember: true }),
      ]);
      setAgents(agentRows);
      setFailed(failedRows);
      setPrinted(printedRows);
      setSettings(prefs);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(errorText(err, "Could not load the printers"));
    }
  }, [router]);

  useRememberedRefresh(load);

  useEffect(() => {
    if (session.ready && !session.token) router.replace("/admin/login");
  }, [router, session.ready, session.token]);

  usePolling(load, { intervalMs: POLL_MS, enabled: signedIn });

  // Once per visit — the menu rarely changes while this page is open.
  useEffect(() => {
    if (!signedIn) return;
    listModifierGroups()
      .then((groups) => setModifierGroupCount(liveModifierGroups(groups).length))
      .catch(() => setModifierGroupCount(0));
  }, [signedIn]);

  const failedRows = useMemo(() => failed || [], [failed]);
  const selectedIds = useMemo(
    () => failedRows.filter((job) => selected[job.id]).map((job) => job.id),
    [failedRows, selected],
  );
  const branches = useMemo(() => settings?.branches || [], [settings]);
  const shopCopies = settings?.print_copies?.custom ? settings.print_copies.copies : null;
  const warnings = useMemo(
    () =>
      [
        modifierAgentWarning(agents || [], modifierGroupCount),
        copiesAgentWarning(agents || [], shopCopies),
        ...(settings?.kot_gaps ?? []).map(kotGapText),
      ].filter((w): w is string => !!w),
    [agents, modifierGroupCount, shopCopies, settings],
  );

  async function run(action: () => Promise<unknown>, fallback: string) {
    setBusy(true);
    try {
      await action();
      setError(null);
      await load();
      return true;
    } catch (err) {
      setError(errorText(err, fallback));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function retryOne(id: string) {
    const ok = await run(
      () => api(`/print-jobs/${id}/retry/`, { method: "POST", body: {} }),
      "Could not retry the slip",
    );
    if (ok) setSelected((s) => ({ ...s, [id]: false }));
  }

  async function retryBulk(allFailed: boolean) {
    const ok = await run(
      () =>
        api("/print-jobs/retry/", {
          method: "POST",
          body: allFailed ? {} : { ids: selectedIds },
        }),
      "Could not retry the slips",
    );
    if (ok) setSelected({});
  }

  async function newRoll(agent: PrintAgent) {
    const ok = await confirm({
      title: "Fitted a new paper roll?",
      body: `${printerDisplayName(agent)} starts counting from a full roll.`,
      confirmLabel: "New roll fitted",
    });
    if (!ok) return;
    await run(
      () => api(`/print-jobs/agents/${agent.id}/new-roll/`, { method: "POST", body: {} }),
      "Could not save the new roll",
    );
  }

  const rows = tab === "failed" ? failedRows : printed;

  return (
    <>
      {dialog}
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}

      <section className="panel" aria-labelledby="printers-head">
        <h2 id="printers-head" style={{ marginTop: 0 }}>
          Printers
        </h2>
        {warnings.map((w) => (
          <p key={w} className="admin-agent-warning" role="note">
            <AdminIcon name="warning" /> {w}
          </p>
        ))}
        {!agents ? (
          error ? (
            <p className="muted">Could not load the printers.</p>
          ) : (
            <AdminListSkeleton rows={2} />
          )
        ) : agents.length === 0 ? (
          <AdminEmptyState
            icon="power"
            title="No printer yet"
            description="Ask MeelMate support to set up the print app on your counter computer so bills and KOTs can print."
          />
        ) : (
          <ul className="lines printer-list">
            {agents.map((a) => {
              const printerOk = agentPrinterOnline(a);
              const paper = paperLine(a.paper);
              const check = selfCheckText(a.self_check);
              return (
                <li key={a.id} className="printer-list-row">
                  <div className="printer-list-head">
                    <strong className="printer-map-name">
                      <span className="printer-map-dot" data-live={a.is_online} aria-hidden="true">
                        {a.is_online ? "●" : "○"}
                      </span>
                      {printerDisplayName(a)}
                      {printerDisplayName(a) !== a.agent_id ? (
                        <span className="printer-map-agent">{a.agent_id}</span>
                      ) : null}
                    </strong>
                    <span className="admin-status" data-status={a.is_online ? undefined : "off"}>
                      {a.is_online ? "Live" : "Offline"}
                    </span>
                  </div>
                  {a.is_online && !printerOk ? (
                    <span className="admin-agent-printer-warn printer-map-meta">
                      <AdminIcon name="warning" /> {agentPrinterStatusText(a)}
                    </span>
                  ) : null}
                  <PrinterSetupChecklist id={`printer-${a.id}`} setup={a.setup} />
                  {a.is_online && (a.printer_warning || "").trim() ? (
                    <span className="admin-agent-printer-warn printer-map-meta">
                      <AdminIcon name="warning" /> {a.printer_warning}
                    </span>
                  ) : null}
                  <span className="printer-map-meta">Prints: {agentPrintsText(a, branches)}</span>
                  {check ? (
                    <span
                      className={
                        check.tone === "warn" ? "admin-agent-printer-warn printer-map-meta" : "muted printer-map-meta"
                      }
                    >
                      {check.tone === "warn" ? <AdminIcon name="warning" /> : null} Morning check: {check.text}
                    </span>
                  ) : null}
                  {paper ? (
                    <span className="printer-paper-live">
                      <span
                        className={
                          paper.tone === "out"
                            ? "ops-printer-trouble printer-map-meta"
                            : paper.tone === "warn"
                              ? "admin-agent-printer-warn printer-map-meta"
                              : "muted printer-map-meta"
                        }
                      >
                        {paper.tone !== "ok" ? <AdminIcon name="warning" /> : null} {paper.text}
                      </span>
                      <AdminAction
                        type="button"
                        className="btn btn-ghost"
                        icon="refresh"
                        showLabel
                        label="New roll fitted"
                        disabled={busy}
                        onClick={() => void newRoll(a)}
                      />
                    </span>
                  ) : null}
                  <span className="muted printer-map-meta">
                    Last seen {format12h(a.last_seen || a.last_poll_at)}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
        {shopCopies ? (
          <p className="muted" style={{ marginTop: "0.75rem" }}>
            Copies: {copiesSummary(shopCopies)}. Two bill copies print as ORIGINAL FOR RECIPIENT
            and DUPLICATE FOR SUPPLIER.
          </p>
        ) : null}
        <p className="muted" style={{ marginTop: "0.75rem" }}>
          Printer setup is managed by MeelMate support.
        </p>
      </section>

      {agents && agents.length > 0 ? <PaperUseReport /> : null}

      <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="slips-head">
        <h2 id="slips-head" style={{ marginTop: 0 }}>
          Slips
        </h2>
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.75rem" }}>
          <AdminAction
            type="button"
            className={tab === "failed" ? "btn btn-primary" : "btn btn-ghost"}
            aria-pressed={tab === "failed"}
            onClick={() => setTab("failed")}
            icon="warning"
            label={`Failed (${failedRows.length})`}
            showLabel
          />
          <AdminAction
            type="button"
            className={tab === "printed" ? "btn btn-primary" : "btn btn-ghost"}
            aria-pressed={tab === "printed"}
            onClick={() => setTab("printed")}
            icon="check"
            label={`Completed (${printed.length})`}
            showLabel
          />
        </div>

        {tab === "failed" && failedRows.length > 0 ? (
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.75rem" }}>
            <AdminAction
              type="button"
              className="btn btn-primary"
              disabled={busy}
              onClick={() => void retryBulk(true)}
              icon="refresh"
              label="Retry all"
              showLabel
            />
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={busy || selectedIds.length === 0}
              onClick={() => void retryBulk(false)}
              icon="refresh"
              label={`Retry selected (${selectedIds.length})`}
              showLabel
            />
          </div>
        ) : null}

        {!failed ? (
          error ? <p className="muted">Could not load the slips.</p> : <AdminListSkeleton />
        ) : rows.length === 0 ? (
          <AdminEmptyState
            icon={tab === "failed" ? "check" : "download"}
            title={tab === "failed" ? "No failed slips" : "No completed slips"}
            description={
              tab === "failed"
                ? "Bills, KOTs and other slips that could not print show up here, so you can print them again."
                : "Bills, KOTs, credit notes and Z reports that printed show up here."
            }
          />
        ) : (
          <ul className="lines">
            {rows.map((job) => {
              const label = printJobLabel(job);
              return (
                <li
                  key={job.id}
                  style={{ flexDirection: "column", alignItems: "stretch", gap: "0.25rem" }}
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
                    {tab === "failed" ? (
                      <label style={{ display: "flex", gap: "0.5rem", alignItems: "center", minHeight: 44 }}>
                        <input
                          type="checkbox"
                          checked={Boolean(selected[job.id])}
                          onChange={(e) => setSelected((s) => ({ ...s, [job.id]: e.target.checked }))}
                        />
                        <strong>{label}</strong>
                      </label>
                    ) : (
                      <strong>{label}</strong>
                    )}
                    {tab === "failed" ? (
                      <AdminAction
                        type="button"
                        className="btn btn-ghost"
                        disabled={busy}
                        onClick={() => void retryOne(job.id)}
                        icon="refresh"
                        label={`Retry ${label}`}
                      />
                    ) : null}
                  </div>
                  <span className="muted" style={{ fontSize: "0.85rem" }}>
                    Queued {format12h(job.queued_at)}
                    {job.printed_at ? ` · Printed ${format12h(job.printed_at)}` : ""}
                    {job.claimed_by ? ` · by ${job.claimed_by}` : ""}
                    {job.device_label ? ` · ${job.device_label}` : ""}
                  </span>
                  {job.error_message ? (
                    <span className="muted" style={{ fontSize: "0.85rem" }}>
                      {job.error_message}
                    </span>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </>
  );
}
