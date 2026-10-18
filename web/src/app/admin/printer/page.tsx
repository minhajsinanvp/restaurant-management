"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { AdminShell } from "@/components/admin/AdminShell";
import { api, ApiError } from "@/lib/admin/api";
import { liveModifierGroups, listModifierGroups } from "@/lib/admin/modifierGroups";
import { formatDateTime } from "@/lib/datetime";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { useTenantFeatures } from "@/lib/admin/useTenantFeatures";
import {
  STATION_AGENT_VERSION,
  agentPrinterOnline,
  agentPrinterStatusText,
  copiesAgentWarning,
  copiesSummary,
  modifierAgentWarning,
  printJobLabel,
  routingWarnings,
  versionAtLeast,
  type BranchPrintSettings,
  type PrintAgent,
  type PrintJobRow,
  type PrintSettings,
  type PrintStation,
} from "@/lib/printing";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";

/** Admin → Printer: agents, kitchen/bar stations, cash drawer, timeout, job history.
 * Contract: docs/v2/types/print-jobs.md. */

type StationDraft = {
  id: string | null;
  name: string;
  code: string;
  branch_id: string;
  is_default_kitchen: boolean;
  is_receipt: boolean;
};

const EMPTY_DRAFT: StationDraft = {
  id: null,
  name: "",
  code: "",
  branch_id: "",
  is_default_kitchen: false,
  is_receipt: false,
};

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
  const tenantFeatures = useTenantFeatures(session.ready && !!session.token);
  const { confirm, dialog } = useConfirmDialog();
  const [agents, setAgents] = useState<PrintAgent[] | null>(null);
  const [stations, setStations] = useState<PrintStation[]>([]);
  const [failed, setFailed] = useState<PrintJobRow[]>([]);
  const [printed, setPrinted] = useState<PrintJobRow[]>([]);
  const [settings, setSettings] = useState<PrintSettings | null>(null);
  const [timeoutDraft, setTimeoutDraft] = useState("15");
  const timeoutDirty = useRef(false); // don't clobber what the owner is typing on refresh
  const [selected, setSelected] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<"failed" | "printed">("failed");
  const [stationDraft, setStationDraft] = useState<StationDraft | null>(null);
  const [assigning, setAssigning] = useState<PrintAgent | null>(null);
  const [assignIds, setAssignIds] = useState<Record<string, boolean>>({});
  /** Live modifier groups (for the agent ≥ 0.5.0 warning); 0 until known or if unavailable. */
  const [modifierGroupCount, setModifierGroupCount] = useState(0);

  const load = useCallback(async () => {
    try {
      const [agentRows, stationRows, failedRows, printedRows, prefs] = await Promise.all([
        api<PrintAgent[]>("/print-jobs/agents/"),
        api<PrintStation[]>("/print-jobs/stations/"),
        api<PrintJobRow[]>("/print-jobs/?status=failed&limit=50"),
        api<PrintJobRow[]>("/print-jobs/?status=printed&limit=50"),
        api<PrintSettings>("/print-jobs/settings/"),
      ]);
      setAgents(agentRows);
      setStations(stationRows);
      setFailed(failedRows);
      setPrinted(printedRows);
      setSettings(prefs);
      if (!timeoutDirty.current) setTimeoutDraft(String(prefs.print_job_timeout_seconds));
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(errorText(err, "Load failed"));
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

  // Once per visit — the menu rarely changes while this page is open (no 10 s polling).
  useEffect(() => {
    if (!session.ready || !session.token) return;
    listModifierGroups()
      .then((groups) => setModifierGroupCount(liveModifierGroups(groups).length))
      .catch(() => setModifierGroupCount(0));
  }, [session.ready, session.token]);

  const selectedIds = useMemo(
    () => Object.keys(selected).filter((id) => selected[id]),
    [selected],
  );
  const branches: BranchPrintSettings[] = settings?.branches || [];
  const multiBranch = branches.length > 1;
  const warnings = useMemo(() => routingWarnings(stations, agents || []), [stations, agents]);
  const modifierWarning = useMemo(
    () => modifierAgentWarning(agents || [], modifierGroupCount),
    [agents, modifierGroupCount],
  );
  const shopCopies = settings?.print_copies?.custom ? settings.print_copies.copies : null;
  const copiesWarning = useMemo(
    () => copiesAgentWarning(agents || [], shopCopies),
    [agents, shopCopies],
  );
  const stationName = useMemo(() => {
    const map = new Map(stations.map((s) => [s.id, s.name]));
    return (id: string) => map.get(id) || "?";
  }, [stations]);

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

  async function saveTimeout() {
    await run(async () => {
      const prefs = await api<PrintSettings>("/print-jobs/settings/", {
        method: "PATCH",
        body: { print_job_timeout_seconds: Number(timeoutDraft) },
      });
      setTimeoutDraft(String(prefs.print_job_timeout_seconds));
      timeoutDirty.current = false;
    }, "Save failed");
  }

  async function saveSwitch(
    patch: Pick<Partial<PrintSettings>, "print_bill_on_close" | "print_kot_on_send">,
  ) {
    await run(
      () => api<PrintSettings>("/print-jobs/settings/", { method: "PATCH", body: patch }),
      "Could not save the print setting",
    );
  }

  async function saveDrawer(branch: BranchPrintSettings, patch: Partial<BranchPrintSettings>) {
    await run(
      () =>
        api<PrintSettings>("/print-jobs/settings/", {
          method: "PATCH",
          body: { branch_id: branch.branch_id, ...patch },
        }),
      "Could not save the cash drawer setting",
    );
  }

  async function retryOne(id: string) {
    const ok = await run(() => api(`/print-jobs/${id}/retry/`, { method: "POST", body: {} }), "Retry failed");
    if (ok) setSelected((s) => ({ ...s, [id]: false }));
  }

  async function retryBulk(allFailed: boolean) {
    const ok = await run(
      () =>
        api("/print-jobs/retry/", {
          method: "POST",
          body: allFailed ? {} : { ids: selectedIds },
        }),
      "Bulk retry failed",
    );
    if (ok) setSelected({});
  }

  function openStation(s?: PrintStation) {
    setStationDraft(
      s
        ? {
            id: s.id,
            name: s.name,
            code: s.code,
            branch_id: s.branch_id,
            is_default_kitchen: s.is_default_kitchen,
            is_receipt: s.is_receipt,
          }
        : {
            ...EMPTY_DRAFT,
            branch_id: branches.find((b) => b.is_default)?.branch_id || branches[0]?.branch_id || "",
            is_default_kitchen: stations.length === 0,
          },
    );
  }

  async function saveStation(e: FormEvent) {
    e.preventDefault();
    if (!stationDraft || !stationDraft.name.trim()) return;
    const d = stationDraft;
    const ok = await run(
      () =>
        d.id
          ? api(`/print-jobs/stations/${d.id}/`, {
              method: "PATCH",
              body: {
                name: d.name.trim(),
                is_default_kitchen: d.is_default_kitchen,
                is_receipt: d.is_receipt,
              },
            })
          : api("/print-jobs/stations/", {
              method: "POST",
              body: {
                name: d.name.trim(),
                code: d.code.trim(),
                branch_id: d.branch_id || null,
                is_default_kitchen: d.is_default_kitchen,
                is_receipt: d.is_receipt,
                sort_order: stations.length,
              },
            }),
      "Could not save the station",
    );
    if (ok) setStationDraft(null);
  }

  async function deleteStation(s: PrintStation) {
    const ok = await confirm({
      title: `Delete station “${s.name}”?`,
      body: "Categories pointing at it fall back to the default kitchen station; queued slips go to agents without stations.",
      confirmLabel: "Delete station",
      danger: true,
    });
    if (!ok) return;
    await run(() => api(`/print-jobs/stations/${s.id}/`, { method: "DELETE" }), "Delete failed");
  }

  async function removeAgent(a: PrintAgent) {
    const ok = await confirm({
      title: `Remove print app “${a.agent_id}”?`,
      body: "It disappears from this list; its printed and failed slips stay. If that print app is started again, it comes back here by itself.",
      confirmLabel: "Remove",
      danger: true,
    });
    if (!ok) return;
    await run(
      () => api(`/print-jobs/agents/${a.id}/`, { method: "DELETE" }),
      "Could not remove the print app",
    );
  }

  function openAssign(agent: PrintAgent) {
    setAssigning(agent);
    setAssignIds(Object.fromEntries(agent.station_ids.map((id) => [id, true])));
  }

  async function saveAssign() {
    if (!assigning) return;
    const ids = Object.keys(assignIds).filter((id) => assignIds[id]);
    const ok = await run(
      () =>
        api(`/print-jobs/agents/${assigning.id}/`, {
          method: "PATCH",
          body: { station_ids: ids },
        }),
      "Could not assign stations",
    );
    if (ok) setAssigning(null);
  }

  const onlineCount = (agents || []).filter((a) => a.is_online).length;
  const rows = tab === "failed" ? failed : printed;

  return (
    <AdminShell>
      {dialog}
      <p className="muted">
        Agents, which slips print, kitchen / bar stations, the cash drawer, failed and completed
        slips, and how long a job waits before it times out (so coming back online does not dump
        old tickets).
      </p>
      {error ? <div className="error">{error}</div> : null}

      <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="agents-head">
        <h2 id="agents-head" style={{ marginTop: 0 }}>
          {!agents
            ? "…"
            : onlineCount > 0
              ? `Live · ${onlineCount} agent${onlineCount === 1 ? "" : "s"}`
              : "Offline"}
        </h2>
        {modifierWarning ? (
          <p className="admin-agent-warning" role="note">
            <AdminIcon name="warning" /> {modifierWarning}
          </p>
        ) : null}
        {!agents ? (
          <p className="muted">Loading…</p>
        ) : agents.length === 0 ? (
          <AdminEmptyState
            icon="settings"
            title="No print agent yet"
            description="Install the MeelMate print agent on the cafe computer so bills and KOTs can print."
          />
        ) : (
          <ul className="lines" style={{ marginTop: "0.75rem" }}>
            {agents.map((a) => {
              const assigned = a.station_ids.length > 0;
              const prints =
                a.routing === "all"
                  ? "Everything not printed by a station agent"
                  : a.stations.map((s) => s.name).join(", ");
              const old = !versionAtLeast(a.agent_version, STATION_AGENT_VERSION);
              return (
                <li
                  key={a.id}
                  style={{ flexDirection: "column", alignItems: "stretch", gap: "0.2rem" }}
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
                    <strong>
                      {a.is_online ? "● Live" : "○ Offline"} · {a.agent_id}
                    </strong>
                    <span style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                      <span className="muted" style={{ fontSize: "0.9rem" }}>
                        {a.transport || "—"}
                        {a.device_label ? ` · ${a.device_label}` : ""}
                      </span>
                      {stations.length > 0 ? (
                        <AdminAction
                          className="btn btn-ghost"
                          icon="settings"
                          label={`Stations for ${a.agent_id}`}
                          disabled={busy}
                          onClick={() => openAssign(a)}
                        />
                      ) : null}
                      {a.is_online ? null : (
                        <AdminAction
                          className="btn btn-ghost"
                          icon="trash"
                          label={`Remove ${a.agent_id}`}
                          disabled={busy}
                          onClick={() => void removeAgent(a)}
                        />
                      )}
                    </span>
                  </div>
                  {a.is_online ? (
                    <span
                      className={agentPrinterOnline(a) ? undefined : "admin-agent-printer-warn"}
                      style={{ fontSize: "0.9rem", overflowWrap: "anywhere" }}
                    >
                      {agentPrinterOnline(a) ? null : <AdminIcon name="warning" />}{" "}
                      {agentPrinterStatusText(a)}
                    </span>
                  ) : null}
                  <span style={{ fontSize: "0.9rem" }}>
                    Prints: {prints}
                    {a.routing === "stations" && !assigned ? (
                      <span className="muted"> (from the agent’s config)</span>
                    ) : null}
                  </span>
                  <span className="muted" style={{ fontSize: "0.85rem" }}>
                    Last seen {format12h(a.last_seen)}
                    {a.os_name ? ` · ${a.os_name}` : ""}
                    {a.agent_version ? ` · v${a.agent_version}` : ""}
                  </span>
                  {old && (stations.length > 0 || branches.some((b) => b.cash_drawer_enabled)) ? (
                    <span className="muted" style={{ fontSize: "0.85rem" }}>
                      <AdminIcon name="warning" /> Update this agent to {STATION_AGENT_VERSION} for
                      station routing and the cash drawer. Until then it prints like an agent
                      without stations and skips drawer kicks.
                    </span>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="slips-head">
        <h2 id="slips-head" style={{ marginTop: 0 }}>
          What prints
        </h2>
        <p className="muted" style={{ marginTop: 0 }}>
          Which slips go to the printer by themselves. Turn KOTs off when the kitchen reads orders
          on the kitchen screen and the printer is only for bills.
        </p>
        {!settings ? (
          <p className="muted">Loading…</p>
        ) : (
          <>
            <ul className="lines">
              <li>
                <label style={{ display: "flex", gap: "0.5rem", alignItems: "flex-start" }}>
                  <input
                    type="checkbox"
                    checked={settings.print_bill_on_close}
                    disabled={busy}
                    onChange={(e) => void saveSwitch({ print_bill_on_close: e.target.checked })}
                  />
                  <span>
                    Print the bill when it is closed
                    <br />
                    <span className="muted">Also credit notes and the day-close Z report.</span>
                  </span>
                </label>
              </li>
              <li>
                <label style={{ display: "flex", gap: "0.5rem", alignItems: "flex-start" }}>
                  <input
                    type="checkbox"
                    checked={settings.print_kot_on_send}
                    disabled={busy}
                    onChange={(e) => void saveSwitch({ print_kot_on_send: e.target.checked })}
                  />
                  <span>
                    Print a KOT when an order is sent to the kitchen
                    <br />
                    <span className="muted">Also add-ons, cancellations and table moves.</span>
                  </span>
                </label>
              </li>
            </ul>
            {shopCopies ? (
              <p className="muted" style={{ marginTop: "0.75rem" }}>
                Copies (set by MeelMate support): {copiesSummary(shopCopies)}. Two bill copies
                print as ORIGINAL FOR RECIPIENT and DUPLICATE FOR SUPPLIER.
              </p>
            ) : null}
            {copiesWarning ? (
              <p className="admin-agent-warning" role="note" style={{ marginTop: "0.75rem" }}>
                <AdminIcon name="warning" /> {copiesWarning}
              </p>
            ) : null}
            {!settings.print_kot_on_send && !tenantFeatures.has("orders.kds") ? (
              <div className="error" role="status" style={{ marginTop: "0.75rem" }}>
                KOTs are off and this shop has no kitchen screen, so the kitchen gets no order
                tickets. Turn KOTs back on, or ask MeelMate support to switch on the kitchen screen.
              </div>
            ) : null}
            {!settings.print_bill_on_close && !settings.print_kot_on_send ? (
              <p className="muted" style={{ marginTop: "0.75rem" }}>
                Nothing prints by itself now. The cash drawer still opens on cash payments if it is
                on below.
              </p>
            ) : null}
          </>
        )}
      </section>

      <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="stations-head">
        <div className="admin-panel-head">
          <h2 id="stations-head">Stations</h2>
          <AdminAction
            className="btn btn-primary"
            icon="plus"
            label="Add station"
            showLabel
            disabled={busy || !settings}
            onClick={() => openStation()}
          />
        </div>
        <p className="muted" style={{ marginTop: 0 }}>
          Send each KOT to the right printer: pick a station on every menu category (Menu →
          Categories). Items without one go to the default kitchen station; bills, credit
          notes, Z reports and drawer kicks go to the receipt station. With no stations every
          agent prints everything.
        </p>
        {warnings.length ? (
          <ul className="muted" role="note" style={{ paddingLeft: "1.1rem" }}>
            {warnings.map((w) => (
              <li key={w}>
                <AdminIcon name="warning" /> {w}
              </li>
            ))}
          </ul>
        ) : null}
        {stations.length === 0 ? (
          <AdminEmptyState
            icon="restaurant"
            title="No stations"
            description="Add Kitchen, Bar or Desserts to split KOTs across printers. A single-printer cafe can skip this."
            actionLabel="Add station"
            onAction={() => openStation()}
          />
        ) : (
          <ul className="lines">
            {stations.map((s) => (
              <li key={s.id} style={{ flexWrap: "wrap", gap: "0.5rem" }}>
                <span style={{ display: "flex", flexDirection: "column", gap: "0.15rem" }}>
                  <strong>
                    {s.name} <span className="muted">({s.code})</span>
                  </strong>
                  <span className="muted" style={{ fontSize: "0.85rem" }}>
                    {[
                      multiBranch ? s.branch_name : "",
                      s.is_default_kitchen ? "Default kitchen" : "",
                      s.is_receipt ? "Receipt (bills)" : "",
                      s.agent_ids.length
                        ? `Agent: ${(agents || [])
                            .filter((a) => s.agent_ids.includes(a.id))
                            .map((a) => a.agent_id)
                            .join(", ")}`
                        : "No agent assigned",
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                </span>
                <span style={{ display: "flex", gap: "0.25rem" }}>
                  <AdminAction
                    icon="edit"
                    label={`Edit ${s.name}`}
                    disabled={busy}
                    onClick={() => openStation(s)}
                  />
                  <AdminAction
                    icon="trash"
                    label={`Delete ${s.name}`}
                    disabled={busy}
                    onClick={() => void deleteStation(s)}
                  />
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="drawer-head">
        <h2 id="drawer-head" style={{ marginTop: 0 }}>
          Cash drawer
        </h2>
        <p className="muted" style={{ marginTop: 0 }}>
          Opens the drawer plugged into the receipt printer when a cash payment is recorded.
          Staff can also open it from the POS (“Open drawer”: manager PIN + reason, logged).
          Needs print agent {STATION_AGENT_VERSION}+.
        </p>
        {branches.length === 0 ? (
          <p className="muted">Loading…</p>
        ) : (
          <ul className="lines">
            {branches.map((b) => (
              <li key={b.branch_id} style={{ flexWrap: "wrap", gap: "0.75rem" }}>
                <label style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                  <input
                    type="checkbox"
                    checked={b.cash_drawer_enabled}
                    disabled={busy}
                    onChange={(e) => void saveDrawer(b, { cash_drawer_enabled: e.target.checked })}
                  />
                  <span>
                    {multiBranch ? `${b.branch_name}: ` : ""}
                    Open the drawer on cash payments
                  </span>
                </label>
                <label style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                  <span className="muted">Kick pin</span>
                  <select
                    value={b.drawer_pin}
                    disabled={busy || !b.cash_drawer_enabled}
                    onChange={(e) =>
                      void saveDrawer(b, { drawer_pin: Number(e.target.value) === 1 ? 1 : 0 })
                    }
                  >
                    <option value={0}>Pin 2 (most drawers)</option>
                    <option value={1}>Pin 5</option>
                  </select>
                </label>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="timeout-head">
        <h2 id="timeout-head" style={{ marginTop: 0 }}>
          Print timeout
        </h2>
        <p className="muted" style={{ marginTop: 0 }}>
          If no agent picks a job up within this many seconds, it fails and will not
          auto-print when the printer comes back. Retry from Failed below. Default 15 (min 5,
          max 600).
        </p>
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "center" }}>
          <label htmlFor="print-timeout" className="muted">
            Seconds
          </label>
          <input
            id="print-timeout"
            type="number"
            min={5}
            max={600}
            value={timeoutDraft}
            onChange={(e) => {
              setTimeoutDraft(e.target.value);
              timeoutDirty.current = true;
            }}
            style={{ width: "6rem" }}
          />
          <AdminAction
            type="button"
            className="btn btn-primary"
            disabled={busy}
            onClick={() => void saveTimeout()}
            icon="save"
            label="Save timeout"
          />
          {settings ? (
            <span className="muted">Current: {settings.print_job_timeout_seconds}s</span>
          ) : null}
        </div>
      </section>

      <section className="panel" style={{ marginTop: "1rem" }} aria-label="Print jobs">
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
            title={`No ${tab === "failed" ? "failed" : "completed"} jobs`}
            description="Bills, KOTs, credit notes, Z reports and drawer kicks show up here."
          />
        ) : (
          <ul className="lines">
            {rows.map((job) => (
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
                    <strong>{printJobLabel(job)}</strong>
                  </label>
                  {tab === "failed" ? (
                    <AdminAction
                      type="button"
                      className="btn btn-ghost"
                      disabled={busy}
                      onClick={() => void retryOne(job.id)}
                      icon="refresh"
                      label={`Retry ${printJobLabel(job)}`}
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
            ))}
          </ul>
        )}
      </section>

      <AdminDrawer
        open={Boolean(stationDraft)}
        title={stationDraft?.id ? "Edit station" : "Add station"}
        onClose={() => setStationDraft(null)}
      >
        {stationDraft ? (
          <form onSubmit={saveStation}>
            <div className="field">
              <label htmlFor="station-name">Name</label>
              <input
                id="station-name"
                value={stationDraft.name}
                maxLength={64}
                placeholder="Kitchen, Bar, Desserts, Counter…"
                onChange={(e) => setStationDraft({ ...stationDraft, name: e.target.value })}
                required
              />
            </div>
            {stationDraft.id ? (
              <p className="muted">
                Code <code>{stationDraft.code}</code> (fixed — menu categories point at it).
              </p>
            ) : (
              <div className="field">
                <label htmlFor="station-code">Code (optional)</label>
                <input
                  id="station-code"
                  value={stationDraft.code}
                  maxLength={32}
                  placeholder="made from the name, e.g. bar"
                  onChange={(e) => setStationDraft({ ...stationDraft, code: e.target.value })}
                />
                <span className="muted" style={{ fontSize: "0.85rem" }}>
                  Use the same code in every branch (e.g. <code>bar</code>) so one menu routes
                  everywhere. Agents can also list it under <code>stations:</code> in config.yaml.
                </span>
              </div>
            )}
            {multiBranch && !stationDraft.id ? (
              <div className="field">
                <label htmlFor="station-branch">Branch</label>
                <select
                  id="station-branch"
                  value={stationDraft.branch_id}
                  onChange={(e) => setStationDraft({ ...stationDraft, branch_id: e.target.value })}
                >
                  {branches.map((b) => (
                    <option key={b.branch_id} value={b.branch_id}>
                      {b.branch_name}
                    </option>
                  ))}
                </select>
              </div>
            ) : null}
            <label style={{ display: "flex", gap: "0.5rem", alignItems: "center", margin: "0.5rem 0" }}>
              <input
                type="checkbox"
                checked={stationDraft.is_default_kitchen}
                onChange={(e) =>
                  setStationDraft({ ...stationDraft, is_default_kitchen: e.target.checked })
                }
              />
              Default kitchen (items whose category has no station)
            </label>
            <label style={{ display: "flex", gap: "0.5rem", alignItems: "center", margin: "0.5rem 0" }}>
              <input
                type="checkbox"
                checked={stationDraft.is_receipt}
                onChange={(e) => setStationDraft({ ...stationDraft, is_receipt: e.target.checked })}
              />
              Receipt printer (bills, credit notes, Z reports, cash drawer)
            </label>
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginTop: "0.75rem" }}>
              <AdminAction
                type="submit"
                className="btn btn-primary"
                icon="save"
                label={stationDraft.id ? "Save station" : "Add station"}
                showLabel
                disabled={busy || !stationDraft.name.trim()}
              />
              <AdminAction
                className="btn btn-ghost"
                icon="close"
                label="Cancel"
                showLabel
                onClick={() => setStationDraft(null)}
              />
            </div>
          </form>
        ) : null}
      </AdminDrawer>

      <AdminDrawer
        open={Boolean(assigning)}
        title={assigning ? `Stations for ${assigning.agent_id}` : "Stations"}
        onClose={() => setAssigning(null)}
      >
        {assigning ? (
          <>
            <p className="muted">
              Tick what this printer prints. None ticked = it prints everything no other live
              station agent takes
              {assigning.declared_stations.length
                ? ` (its config.yaml lists: ${assigning.declared_stations.join(", ")})`
                : ""}
              .
            </p>
            <fieldset style={{ border: 0, padding: 0, margin: 0 }}>
              <legend className="muted" style={{ padding: 0 }}>
                Stations
              </legend>
              {stations.map((s) => (
                <label
                  key={s.id}
                  style={{ display: "flex", gap: "0.5rem", alignItems: "center", margin: "0.4rem 0" }}
                >
                  <input
                    type="checkbox"
                    checked={Boolean(assignIds[s.id])}
                    onChange={(e) => setAssignIds((m) => ({ ...m, [s.id]: e.target.checked }))}
                  />
                  {s.name}
                  {multiBranch ? <span className="muted"> · {s.branch_name}</span> : null}
                  {s.agent_ids.some((id) => id !== assigning.id) ? (
                    <span className="muted">
                      {" "}
                      · also {s.agent_ids.filter((id) => id !== assigning.id).length} other agent(s)
                    </span>
                  ) : null}
                </label>
              ))}
            </fieldset>
            <p className="muted" style={{ fontSize: "0.85rem" }}>
              Now: {assigning.station_ids.length ? assigning.station_ids.map(stationName).join(", ") : "everything else"}
            </p>
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginTop: "0.75rem" }}>
              <AdminAction
                className="btn btn-primary"
                icon="save"
                label="Save stations"
                showLabel
                disabled={busy}
                onClick={() => void saveAssign()}
              />
              <AdminAction
                className="btn btn-ghost"
                icon="close"
                label="Cancel"
                showLabel
                onClick={() => setAssigning(null)}
              />
            </div>
          </>
        ) : null}
      </AdminDrawer>
    </AdminShell>
  );
}
