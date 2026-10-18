"use client";

import { useCallback, useEffect, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { api, ApiError } from "@/lib/admin/api";
import { opsApi, type OpsShop } from "@/lib/admin/opsShops";
import { formatDateTime } from "@/lib/datetime";
import {
  COPY_KINDS,
  MAX_COPIES,
  agentPrinterOnline,
  agentPrinterStatusText,
  copiesAgentWarning,
  type PrintAgent,
  type PrintCopies,
  type PrintCopiesState,
} from "@/lib/printing";
import { usePolling } from "@/lib/ui/usePolling";

const AGENTS_POLL_MS = 15_000;

type Props = {
  shop: OpsShop;
  busy: boolean;
  /** Switch the shop's Printers module on (saved modules + `hardware.print`). */
  onTurnOnPrinters: () => void;
};

/**
 * Superadmin → shop → Printers: the shop's print apps, read-only (print-jobs.md § Ops), and
 * copies per print kind (§ Copies). Stations and removing old apps stay with the shop owner
 * in Admin → Printer.
 */
export function OpsShopPrinters({ shop, busy, onTurnOnPrinters }: Props) {
  const [agents, setAgents] = useState<PrintAgent[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setAgents(await api<PrintAgent[]>(`/ops/tenants/${shop.id}/print-agents/`, opsApi));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load print apps");
    }
  }, [shop.id]);

  usePolling(load, { intervalMs: AGENTS_POLL_MS });

  const moduleOn = (shop.features || []).includes("hardware.print");
  const online = (agents || []).filter((a) => a.is_online).length;

  return (
    <>
      <section className="panel" aria-labelledby="ops-printers-head">
        <div className="admin-panel-head">
          <h2 id="ops-printers-head">
            {!agents
              ? "Print apps"
              : `Print apps · ${online} running${agents.length > online ? ` · ${agents.length - online} offline` : ""}`}
          </h2>
          <p className="muted">
            Live from each print app’s heartbeat (refreshes every 15 s). The shop owner assigns
            stations and removes old apps in Admin → Printer.
          </p>
        </div>
        {error ? <div className="error">{error}</div> : null}
        {!moduleOn && agents && agents.length > 0 ? (
          <div className="admin-agent-warning" role="note" style={{ flexWrap: "wrap" }}>
            <AdminIcon name="warning" />
            <span style={{ flex: "1 1 16rem" }}>
              This shop prints, but its Printers module is off, so the owner has no Printer page.
            </span>
            <AdminAction
              type="button"
              className="btn btn-primary"
              icon="power"
              label="Turn on Printers"
              showLabel
              disabled={busy}
              onClick={onTurnOnPrinters}
            />
          </div>
        ) : null}
        {!agents ? (
          <p className="muted">Loading…</p>
        ) : agents.length === 0 ? (
          <AdminEmptyState
            icon="power"
            title="No print app connected yet"
            description="Give the shop its print token (Superadmin → Printer) and start the MeelMate print app on the counter computer."
          />
        ) : (
          <ul className="lines" style={{ marginTop: "0.75rem" }}>
            {agents.map((a) => {
              const printerOk = agentPrinterOnline(a);
              const prints =
                a.routing === "all"
                  ? "Everything not printed by a station app"
                  : a.stations.map((s) => s.name).join(", ");
              const seen = a.last_seen || a.last_poll_at;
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
                    }}
                  >
                    <strong>
                      {a.is_online ? "● Running" : "○ Offline"} · {a.agent_id}
                    </strong>
                    <span className="muted" style={{ fontSize: "0.9rem" }}>
                      {a.transport || "—"}
                      {a.device_label ? ` · ${a.device_label}` : ""}
                    </span>
                  </div>
                  {a.is_online ? (
                    <span
                      className={printerOk ? undefined : "admin-agent-printer-warn"}
                      style={{ fontSize: "0.9rem", overflowWrap: "anywhere" }}
                    >
                      {printerOk ? null : <AdminIcon name="warning" />} {agentPrinterStatusText(a)}
                    </span>
                  ) : null}
                  <span style={{ fontSize: "0.9rem" }}>Prints: {prints}</span>
                  <span className="muted" style={{ fontSize: "0.85rem" }}>
                    Last seen {seen ? formatDateTime(seen, seen) : "never"}
                    {a.os_name ? ` · ${a.os_name}` : ""}
                    {a.agent_version ? ` · v${a.agent_version}` : ""}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </section>
      <OpsPrintCopies shopId={shop.id} agents={agents || []} />
    </>
  );
}

function OpsPrintCopies({ shopId, agents }: { shopId: string; agents: PrintAgent[] }) {
  const [saved, setSaved] = useState<PrintCopiesState | null>(null);
  const [draft, setDraft] = useState<PrintCopies | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api<PrintCopiesState>(`/ops/tenants/${shopId}/print-copies/`, opsApi)
      .then((data) => {
        if (cancelled) return;
        setSaved(data);
        setDraft(data.copies);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "Could not load copies");
      });
    return () => {
      cancelled = true;
    };
  }, [shopId]);

  async function save() {
    if (!draft) return;
    setSaving(true);
    setError(null);
    setNote(null);
    try {
      const data = await api<PrintCopiesState>(`/ops/tenants/${shopId}/print-copies/`, {
        method: "PATCH",
        ...opsApi,
        body: draft,
      });
      setSaved(data);
      setDraft(data.copies);
      setNote("Saved. New slips print with these copies.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save copies");
    } finally {
      setSaving(false);
    }
  }

  const dirty =
    !!draft && !!saved && COPY_KINDS.some((k) => draft[k.key] !== saved.copies[k.key]);
  const warning = copiesAgentWarning(agents, draft);

  return (
    <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="ops-copies-head">
      <div className="admin-panel-head">
        <h2 id="ops-copies-head">Copies per print</h2>
        <AdminAction
          type="button"
          className="btn btn-primary"
          icon="save"
          label={saving ? "Saving…" : "Save copies"}
          showLabel
          disabled={saving || !draft || (!dirty && !!saved?.custom)}
          onClick={() => void save()}
        />
        <p className="muted">
          How many slips each print makes. The shop owner sees these on Admin → Printer but
          cannot change them.
          {saved && !saved.custom
            ? " Not set yet: until you save, KOT copies come from each print app’s own setting."
            : ""}
        </p>
      </div>
      {error ? <div className="error">{error}</div> : null}
      {warning ? (
        <p className="admin-agent-warning" role="note">
          <AdminIcon name="warning" /> {warning}
        </p>
      ) : null}
      {!draft ? (
        <p className="muted">Loading…</p>
      ) : (
        <ul className="lines">
          {COPY_KINDS.map((k) => (
            <li key={k.key} style={{ flexWrap: "wrap", gap: "0.75rem" }}>
              <label
                htmlFor={`ops-copies-${k.key}`}
                style={{ display: "flex", flexDirection: "column", flex: "1 1 14rem" }}
              >
                <strong>{k.label}</strong>
                {k.hint ? (
                  <span className="muted" style={{ fontSize: "0.85rem" }}>
                    {k.hint}
                  </span>
                ) : null}
              </label>
              <select
                id={`ops-copies-${k.key}`}
                value={draft[k.key]}
                disabled={saving}
                onChange={(e) => setDraft({ ...draft, [k.key]: Number(e.target.value) })}
              >
                {Array.from({ length: MAX_COPIES }, (_, i) => i + 1).map((n) => (
                  <option key={n} value={n}>
                    {n} {n === 1 ? "copy" : "copies"}
                  </option>
                ))}
              </select>
            </li>
          ))}
        </ul>
      )}
      {note ? (
        <p className="muted" role="status" style={{ marginTop: "0.75rem" }}>
          {note}
        </p>
      ) : null}
    </section>
  );
}
