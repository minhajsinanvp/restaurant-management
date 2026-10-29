"use client";

import { useEffect, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { api, ApiError } from "@/lib/admin/api";
import { opsApi } from "@/lib/admin/opsShops";
import { PAID_BILL_PRINT_CHOICES, type PaidBillPrint } from "@/lib/shopProfile";

type BillPrintingState = { paid_bill_print: PaidBillPrint };

/**
 * Superadmin → shop → Printers → **Bill printing** (quick-bill.md § Printing when a bill is paid):
 * print every time a bill is paid, not again after a pre-bill, or only when asked. Superadmin only
 * since 2026-10-29 (it was on Admin → Printer before); the shop doesn't see it. Loads and saves
 * `paid_bill_print` on `/ops/tenants/<id>/bill-printing/`.
 */
export function OpsBillPrinting({ shopId }: { shopId: string }) {
  const [saved, setSaved] = useState<PaidBillPrint | null>(null);
  const [draft, setDraft] = useState<PaidBillPrint | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const url = `/ops/tenants/${shopId}/bill-printing/`;

  useEffect(() => {
    let cancelled = false;
    api<BillPrintingState>(url, opsApi)
      .then((data) => {
        if (cancelled) return;
        setSaved(data.paid_bill_print);
        setDraft(data.paid_bill_print);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "Could not load bill printing");
      });
    return () => {
      cancelled = true;
    };
  }, [url]);

  async function save() {
    if (!draft) return;
    setSaving(true);
    setError(null);
    setNote(null);
    try {
      const data = await api<BillPrintingState>(url, {
        method: "PATCH",
        ...opsApi,
        body: { paid_bill_print: draft },
      });
      setSaved(data.paid_bill_print);
      setDraft(data.paid_bill_print);
      setNote("Saved. Applies to the next bill paid.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save bill printing");
    } finally {
      setSaving(false);
    }
  }

  const dirty = !!draft && draft !== saved;

  return (
    <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="ops-bill-printing-head">
      <div className="admin-panel-head">
        <h2 id="ops-bill-printing-head">Bill printing</h2>
        <AdminAction
          type="button"
          className="btn btn-primary"
          icon="save"
          label={saving ? "Saving…" : "Save bill printing"}
          showLabel
          disabled={saving || !dirty}
          onClick={() => void save()}
        />
        <p className="muted">What prints when a bill is paid. The shop owner doesn’t see this.</p>
      </div>
      {error ? <div className="error">{error}</div> : null}
      {!draft ? (
        error ? null : <p className="muted">Loading…</p>
      ) : (
        <fieldset disabled={saving} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
          <legend className="muted" style={{ padding: 0, marginBottom: "0.5rem" }}>
            When a bill is paid
          </legend>
          <ul className="lines">
            {PAID_BILL_PRINT_CHOICES.map((c) => (
              <li key={c.value}>
                <label
                  style={{ display: "flex", gap: "0.75rem", alignItems: "flex-start", flex: "1 1 auto", cursor: "pointer" }}
                >
                  <input
                    type="radio"
                    name={`ops-bill-printing-${shopId}`}
                    value={c.value}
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
