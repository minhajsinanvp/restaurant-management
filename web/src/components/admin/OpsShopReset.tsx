"use client";

import { useCallback, useEffect, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { PrinterTickBox } from "@/components/admin/PrinterTickBox";
import { api, ApiError } from "@/lib/admin/api";
import {
  resetBlockedReason,
  resetDoneText,
  resetPlanLines,
  type OpsResetPreview,
  type OpsResetResult,
} from "@/lib/admin/opsShopReset";
import { opsApi, type OpsShop } from "@/lib/admin/opsShops";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";

import "@/styles/ops-clear-data.css";

type Props = {
  shop: OpsShop;
  /** The page is saving something else: keep the button off meanwhile. */
  busy: boolean;
  /** After a reset: reload the shop (its Delete blocker may have changed). */
  onDone: () => void;
};

/**
 * Superadmin → shop → Shop details → Reset for go-live (ops-admin.md § Reset a shop for
 * go-live): a trial shop's test bills, orders, audit log and other activity are deleted for good and
 * bill numbers start again at 1; menu, settings and printers stay.
 */
export function OpsShopReset({ shop, busy, onDone }: Props) {
  const { prompt, dialog } = useConfirmDialog();
  const [preview, setPreview] = useState<OpsResetPreview | null>(null);
  const [removeStaff, setRemoveStaff] = useState(false);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const url = `/ops/tenants/${shop.id}/reset/`;

  const load = useCallback(async () => {
    try {
      setPreview(await api<OpsResetPreview>(url, opsApi));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load reset");
    }
  }, [url]);

  useEffect(() => {
    void load();
  }, [load]);

  const blocked = resetBlockedReason(preview, removeStaff);
  const off = busy || working;
  const groups = preview?.groups ?? [];

  async function runReset() {
    if (!preview || blocked) return;
    const slug = shop.slug;
    const typed = await prompt({
      title: `Reset ${shop.name} for go-live?`,
      body: (
        <>
          <p>These are deleted for good:</p>
          <ul className="ops-clear-plan">
            {resetPlanLines(preview, removeStaff).map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <p>
            Menu, prices, tables, printers and shop settings stay. Make sure no counter is billing
            right now. This can&apos;t be undone.
          </p>
        </>
      ),
      label: `Type the shop code ${slug} to confirm`,
      placeholder: slug,
      confirmLabel: "Reset shop",
      danger: true,
      validate: (v) => (v.trim().toLowerCase() === slug ? null : "Type the shop code exactly."),
    });
    if (typed === null) return;
    setWorking(true);
    setError(null);
    setNote(null);
    try {
      const data = await api<{ reset: OpsResetResult }>(url, {
        method: "POST",
        ...opsApi,
        body: { confirm_slug: typed.trim(), remove_staff: removeStaff },
      });
      setNote(resetDoneText(data.reset));
      setRemoveStaff(false);
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Reset failed");
    } finally {
      await load();
      setWorking(false);
    }
  }

  return (
    <section className="panel ops-reset" style={{ marginTop: "1rem" }} aria-labelledby="ops-reset-title">
      {dialog}
      <div className="admin-panel-head">
        <h2 id="ops-reset-title">Reset for go-live</h2>
        <AdminAction
          type="button"
          className="btn btn-danger"
          icon="refresh"
          label={working ? "Working…" : "Reset shop"}
          showLabel
          disabled={off || !!blocked}
          onClick={() => void runReset()}
        />
        <p className="muted">
          For a trial shop that is about to go live: its test bills, orders, audit log and other
          activity are deleted for good, and bill numbers start again at 1. Menu, prices, tables,
          printers and shop settings stay.
        </p>
      </div>

      {preview ? (
        <>
          <ul className="ops-reset-counts" aria-label="Deleted by a reset">
            {groups.map((g) => (
              <li key={g.key} data-zero={g.count === 0 ? "" : undefined}>
                <span>{g.label}</span>
                <strong>{g.count}</strong>
              </li>
            ))}
          </ul>
          {preview.next_bill_no !== null && preview.next_bill_no > 1 ? (
            <p className="ops-reset-line">
              Next bill number is <strong>{preview.next_bill_no}</strong>; after a reset it is{" "}
              <strong>1</strong>.
            </p>
          ) : null}
          <p className="ops-reset-line muted">
            Kept: menu and prices, add-ons, GST rates, tables, stock items (quantity set to 0),
            suppliers, printers and the print app, shop settings and the owner login. The audit log
            keeps only a line saying when the shop was reset.
          </p>
          <PrinterTickBox
            id="ops-reset-staff"
            title="Also remove staff logins"
            hint={
              preview.staff_logins > 0
                ? `${preview.staff_logins} ${preview.staff_logins === 1 ? "login" : "logins"} besides the owner. The owner always stays.`
                : "This shop has no staff logins besides the owner."
            }
            checked={removeStaff}
            disabled={off || preview.staff_logins === 0 || !!preview.blocked}
            onChange={setRemoveStaff}
          />
          {blocked ? (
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
    </section>
  );
}
