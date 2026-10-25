"use client";

import { useEffect, useState } from "react";

import { api, ApiError } from "@/lib/admin/api";
import { PAID_BILL_PRINT_CHOICES, type PaidBillPrint, type ShopSettings } from "@/lib/shopProfile";

import "@/styles/shop-profile.css";

/**
 * Admin → Printer → **Bill printing** (quick-bill.md § Printing when a bill is paid): print every
 * time a bill is paid, not again after a pre-bill, or only when asked. Moved here from Shop
 * profile on 2026-10-25 so all print settings sit on the Printer page. Loads and saves only
 * `paid_bill_print` on `/tenant/settings/`; hidden when the API has no such setting or this user
 * can't read shop settings. Owners and managers change it; others see it.
 */
export function BillPrintingPanel({ canEdit }: { canEdit: boolean }) {
  const [value, setValue] = useState<PaidBillPrint | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api<ShopSettings>("/tenant/settings/")
      .then((data) => {
        if (!cancelled && data.paid_bill_print) setValue(data.paid_bill_print);
      })
      .catch(() => {
        // No access or an older API: the panel stays hidden.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function save(next: PaidBillPrint) {
    if (busy || !canEdit || next === value) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const data = await api<ShopSettings>("/tenant/settings/", {
        method: "PATCH",
        body: { paid_bill_print: next },
      });
      setValue(data.paid_bill_print ?? next);
      setNote("Saved — applies to the next bill paid.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save — check your connection");
    } finally {
      setBusy(false);
    }
  }

  if (!value) return null;
  return (
    <section className="panel sp-packing" style={{ marginTop: "1rem" }} aria-labelledby="bill-printing-title">
      <h2 id="bill-printing-title" style={{ marginTop: 0 }}>
        Bill printing
      </h2>
      <fieldset className="sp-regimes" disabled={!canEdit || busy}>
        <legend>When a bill is paid</legend>
        {PAID_BILL_PRINT_CHOICES.map((c) => (
          <label key={c.value} className={`sp-regime${value === c.value ? " is-on" : ""}`}>
            <input
              type="radio"
              name="paid_bill_print"
              value={c.value}
              checked={value === c.value}
              onChange={() => void save(c.value)}
            />
            <span>
              <strong>{c.label}</strong>
              <span className="sp-hint">{c.help}</span>
            </span>
          </label>
        ))}
      </fieldset>
      {!canEdit ? <p className="sp-hint">Only the owner or a manager can change this.</p> : null}
      {error ? (
        <p className="sp-error" role="alert">
          {error}
        </p>
      ) : note ? (
        <p className="sp-hint" role="status">
          {note}
        </p>
      ) : null}
    </section>
  );
}
