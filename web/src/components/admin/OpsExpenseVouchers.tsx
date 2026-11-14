"use client";

import { useEffect, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { api, ApiError } from "@/lib/admin/api";
import { opsApi } from "@/lib/admin/opsShops";

type VoucherSwitch = { expense_voucher_print: boolean };

/**
 * Superadmin → shop → Printers: **Print expense vouchers** On / Off (expenses.md § Voucher slip,
 * `GET|PATCH /ops/tenants/<id>/expenses/`). Open whatever the shop's Expenses switch is; the
 * shop owner doesn't see it.
 */
export function OpsExpenseVouchers({ shopId }: { shopId: string }) {
  const url = `/ops/tenants/${shopId}/expenses/`;
  const [saved, setSaved] = useState<boolean | null>(null);
  const [draft, setDraft] = useState<boolean | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api<VoucherSwitch>(url, opsApi)
      .then((d) => {
        if (!live) return;
        setSaved(d.expense_voucher_print);
        setDraft(d.expense_voucher_print);
      })
      .catch((err) => {
        if (live) setError(err instanceof ApiError ? err.message : "Could not load the voucher setting");
      });
    return () => {
      live = false;
    };
  }, [url]);

  async function save() {
    if (draft === null || draft === saved) return;
    setSaving(true);
    setError(null);
    setNote(null);
    try {
      const d = await api<VoucherSwitch>(url, { method: "PATCH", ...opsApi, body: { expense_voucher_print: draft } });
      setSaved(d.expense_voucher_print);
      setDraft(d.expense_voucher_print);
      setNote(
        d.expense_voucher_print
          ? "Saved. Every new expense prints its voucher."
          : "Saved. Vouchers print only when staff tap Print on an entry.",
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save the voucher setting");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="panel" aria-labelledby="ops-exp-vouchers-head" style={{ marginTop: "1rem" }}>
      <div className="admin-panel-head">
        <h2 id="ops-exp-vouchers-head">Print expense vouchers</h2>
        <AdminAction
          type="button"
          className="btn btn-primary"
          icon="save"
          label={saving ? "Saving…" : "Save vouchers"}
          showLabel
          disabled={saving || draft === null || draft === saved}
          onClick={() => void save()}
        />
        <p className="muted">
          A voucher slip for each expense and salary payment (Expenses module). Print app 1.2.8 or newer prints it on
          the bill printer; older print apps print it from the browser.
        </p>
      </div>
      {error ? <div className="error">{error}</div> : null}
      {draft === null ? (
        error ? null : <p className="muted">Loading…</p>
      ) : (
        <fieldset disabled={saving} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
          <legend className="muted" style={{ padding: 0, marginBottom: "0.5rem" }}>
            Voucher on every new expense
          </legend>
          <ul className="lines">
            {[
              { value: true, label: "On", help: "Save prints the voucher at once (Save & print voucher)." },
              { value: false, label: "Off", help: "Nothing prints by itself. Staff can still tap Print on an entry." },
            ].map((c) => (
              <li key={String(c.value)}>
                <label style={{ display: "flex", gap: "0.75rem", alignItems: "flex-start", flex: "1 1 auto", cursor: "pointer" }}>
                  <input
                    type="radio"
                    name={`ops-exp-voucher-${shopId}`}
                    checked={draft === c.value}
                    onChange={() => setDraft(c.value)}
                    style={{ marginTop: "0.2rem" }}
                  />
                  <span style={{ display: "flex", flexDirection: "column" }}>
                    <strong>{c.label}</strong>
                    <span className="muted" style={{ fontSize: "0.85rem" }}>
                      {c.help}
                    </span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </fieldset>
      )}
      {note ? (
        <p className="muted" role="status" style={{ marginTop: "0.75rem" }}>
          {note}
        </p>
      ) : null}
    </section>
  );
}
