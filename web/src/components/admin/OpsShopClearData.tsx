"use client";

import { useCallback, useEffect, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { PrinterTickBox } from "@/components/admin/PrinterTickBox";
import { api, ApiError } from "@/lib/admin/api";
import {
  clearBlockedReason,
  clearCountsText,
  clearPlanLines,
  type OpsClearOverview,
  type OpsShopDataClear,
} from "@/lib/admin/opsClearData";
import { opsApi, type OpsShop } from "@/lib/admin/opsShops";
import { formatDateTime } from "@/lib/datetime";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";

import "@/styles/ops-clear-data.css";

type Props = {
  shop: OpsShop;
  /** The page is saving something else: keep these buttons off meanwhile. */
  busy: boolean;
};

/**
 * Superadmin → shop → Shop details → Clear data (ops-admin.md § Clear shop data): tick
 * modules, type the shop code, and their rows are hidden (never deleted). Each past clear
 * can be restored once.
 */
export function OpsShopClearData({ shop, busy }: Props) {
  const { confirm, prompt, dialog } = useConfirmDialog();
  const [overview, setOverview] = useState<OpsClearOverview | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const base = `/ops/tenants/${shop.id}/clear-data/`;

  const load = useCallback(async () => {
    try {
      setOverview(await api<OpsClearOverview>(base, opsApi));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load clear data");
    }
  }, [base]);

  useEffect(() => {
    void load();
  }, [load]);

  const modules = overview?.modules ?? [];
  const blocked = clearBlockedReason(selected, overview);
  const off = busy || working;
  const allWithRows = modules.filter((m) => m.count > 0).map((m) => m.key);
  const allTicked = allWithRows.length > 0 && allWithRows.every((k) => selected.has(k));

  function toggle(key: string, on: boolean) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (on) next.add(key);
      else next.delete(key);
      return next;
    });
  }

  async function runClear() {
    if (!overview || blocked) return;
    const slug = shop.slug;
    const typed = await prompt({
      title: `Clear data on ${shop.name}?`,
      body: (
        <>
          <p>These are hidden from the shop:</p>
          <ul className="ops-clear-plan">
            {clearPlanLines(selected, modules).map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <p>Nothing is deleted, and you can restore it below. Bills and orders are never touched.</p>
        </>
      ),
      label: `Type the shop code ${slug} to confirm`,
      placeholder: slug,
      confirmLabel: "Clear data",
      danger: true,
      validate: (v) => (v.trim().toLowerCase() === slug ? null : "Type the shop code exactly."),
    });
    if (typed === null) return;
    setWorking(true);
    setError(null);
    setNote(null);
    try {
      const data = await api<{ clear: OpsShopDataClear }>(base, {
        method: "POST",
        ...opsApi,
        body: { modules: [...selected], confirm_slug: typed.trim() },
      });
      setNote(`Cleared: ${clearCountsText(data.clear.counts, modules)}. You can restore it below.`);
      setSelected(new Set());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Clear failed");
    } finally {
      await load();
      setWorking(false);
    }
  }

  async function runRestore(row: OpsShopDataClear) {
    const ok = await confirm({
      title: `Restore the clear from ${formatDateTime(row.created_at)}?`,
      body: `Switches back on: ${clearCountsText(row.counts, modules)}. Anything the shop already added back stays as it is.`,
      confirmLabel: "Restore",
    });
    if (!ok) return;
    setWorking(true);
    setError(null);
    setNote(null);
    try {
      const data = await api<{ clear: OpsShopDataClear }>(`${base}${row.id}/restore/`, {
        method: "POST",
        ...opsApi,
        body: {},
      });
      setNote(`Restored: ${clearCountsText(data.clear.restore_counts, modules)}.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Restore failed");
    } finally {
      await load();
      setWorking(false);
    }
  }

  return (
    <section className="panel ops-clear" style={{ marginTop: "1rem" }} aria-labelledby="ops-clear-title">
      {dialog}
      <div className="admin-panel-head">
        <h2 id="ops-clear-title">Clear data</h2>
        <AdminAction
          type="button"
          className="btn btn-danger"
          icon="trash"
          label={working ? "Working…" : "Clear ticked"}
          showLabel
          disabled={off || !!blocked}
          onClick={() => void runClear()}
        />
        <p className="muted">
          Hide one part of the shop, for example a test menu. Nothing is deleted, and each clear can
          be restored. Bills, orders, cash desk, attendance and reports are never touched.
        </p>
      </div>

      {overview ? (
        <>
          <div className="ops-clear-toolbar">
            <AdminAction
              type="button"
              className="btn btn-ghost"
              icon={allTicked ? "close" : "check"}
              label={allTicked ? "Untick all" : "Tick all"}
              showLabel
              disabled={off || allWithRows.length === 0}
              onClick={() => setSelected(allTicked ? new Set() : new Set(allWithRows))}
            />
          </div>
          <div className="ops-clear-grid" role="group" aria-label="Modules to clear">
            {modules.map((m) => (
              <PrinterTickBox
                key={m.key}
                id={`ops-clear-${m.key}`}
                title={m.label}
                hint={`${m.summary}. ${m.hint}`}
                note={
                  m.key === "tables" && overview.open_table_tickets > 0
                    ? "Open table tickets: bill or cancel them first"
                    : undefined
                }
                checked={selected.has(m.key)}
                disabled={off || (m.count === 0 && !selected.has(m.key))}
                onChange={(on) => toggle(m.key, on)}
              />
            ))}
          </div>
          {blocked && selected.size > 0 ? (
            <p className="ops-clear-blocked" role="status">
              {blocked}
            </p>
          ) : null}
        </>
      ) : !error ? (
        <p className="muted">Loading…</p>
      ) : null}

      {note ? (
        <p className="ops-clear-note" role="status">
          {note}
        </p>
      ) : null}
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}

      {overview && overview.history.length > 0 ? (
        <div className="ops-clear-history">
          <h3>Past clears</h3>
          <ul>
            {overview.history.map((row) => (
              <li key={row.id} className="ops-clear-row">
                <div className="ops-clear-row-copy">
                  <strong>{clearCountsText(row.counts, modules)}</strong>
                  <span className="muted">
                    {formatDateTime(row.created_at)}
                    {row.cleared_by ? ` · by ${row.cleared_by}` : ""}
                  </span>
                  {row.restore_notes.map((n) => (
                    <span key={n} className="ops-clear-row-note">
                      {n}
                    </span>
                  ))}
                </div>
                {row.restored_at ? (
                  <span className="admin-status" data-status="active">
                    Restored {formatDateTime(row.restored_at)}
                  </span>
                ) : (
                  <AdminAction
                    type="button"
                    className="btn btn-secondary"
                    icon="refresh"
                    label="Restore"
                    showLabel
                    disabled={off}
                    onClick={() => void runRestore(row)}
                  />
                )}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}
