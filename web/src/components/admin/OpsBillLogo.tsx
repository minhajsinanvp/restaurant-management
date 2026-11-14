"use client";

import { useEffect, useId, useRef, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { api, apiUpload, ApiError } from "@/lib/admin/api";
import { opsApi } from "@/lib/admin/opsShops";
import { billLogoFileError } from "@/lib/printSetup";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";

/** `GET|PATCH|POST|DELETE /ops/tenants/<id>/bill-logo/` answer (print-jobs.md § 7. Shop logo on bill). */
export type BillLogoState = { bill_logo_url: string | null; bill_logo_enabled: boolean };

function errorWithRef(err: unknown, fallback: string): string {
  if (!(err instanceof ApiError)) return fallback;
  return err.requestId ? `${err.message} (Ref: ${err.requestId})` : err.message;
}

/**
 * Superadmin → shop → Printers → **Logo on bills**: upload a PNG / JPEG (≤ 300 KB, checked here
 * first), preview it, switch it on or off, remove it. The print app prints it in black and white
 * above the shop name from the next bill.
 */
export function OpsBillLogo({ shopId }: { shopId: string }) {
  const url = `/ops/tenants/${shopId}/bill-logo/`;
  const inputId = useId();
  const fileRef = useRef<HTMLInputElement>(null);
  const { confirm, dialog } = useConfirmDialog();
  const [state, setState] = useState<BillLogoState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api<BillLogoState>(url, opsApi)
      .then((data) => {
        if (!cancelled) setState(data);
      })
      .catch((err) => {
        if (!cancelled) setError(errorWithRef(err, "Could not load the bill logo"));
      });
    return () => {
      cancelled = true;
    };
  }, [url]);

  async function run(action: () => Promise<BillLogoState>, done: string, fallback: string) {
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      setState(await action());
      setNote(done);
    } catch (err) {
      setError(errorWithRef(err, fallback));
    } finally {
      setBusy(false);
    }
  }

  async function upload(file: File | undefined) {
    if (!file) return;
    const bad = billLogoFileError(file);
    if (bad) {
      setError(bad);
      setNote(null);
      if (fileRef.current) fileRef.current.value = "";
      return;
    }
    const formData = new FormData();
    formData.append("logo", file);
    await run(
      () => apiUpload<BillLogoState>(url, { ...opsApi, formData }),
      "Logo saved. Turn on Show logo on bills to print it.",
      "Could not upload the logo",
    );
    if (fileRef.current) fileRef.current.value = "";
  }

  async function remove() {
    const ok = await confirm({
      title: "Remove the bill logo?",
      body: "Bills print without a logo from the next bill.",
      confirmLabel: "Remove logo",
      danger: true,
    });
    if (!ok) return;
    await run(() => api<BillLogoState>(url, { method: "DELETE", ...opsApi }), "Logo removed.", "Could not remove the logo");
  }

  return (
    <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="ops-bill-logo-head">
      {dialog}
      <div className="admin-panel-head">
        <h2 id="ops-bill-logo-head">Logo on bills</h2>
        <p className="muted">
          PNG or JPEG, up to 300 KB. Printed in black and white above the shop name. A simple dark
          logo on a white background prints best.
        </p>
      </div>
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}
      {!state ? (
        error ? null : <p className="muted">Loading…</p>
      ) : (
        <div className="bill-logo">
          <div className="bill-logo-preview">
            {state.bill_logo_url ? (
              // eslint-disable-next-line @next/next/no-img-element -- an uploaded file on the API host
              <img src={state.bill_logo_url} alt="Bill logo preview" />
            ) : (
              <span className="muted">No logo yet</span>
            )}
          </div>
          <div className="bill-logo-actions">
            <AdminAction
              type="button"
              className="btn btn-secondary"
              icon="upload"
              showLabel
              label={state.bill_logo_url ? "Change logo" : "Upload logo"}
              disabled={busy}
              onClick={() => fileRef.current?.click()}
            />
            <input
              ref={fileRef}
              id={inputId}
              className="printer-map-sr"
              type="file"
              accept="image/png,image/jpeg"
              tabIndex={-1}
              aria-hidden="true"
              disabled={busy}
              onChange={(e) => void upload(e.target.files?.[0])}
            />
            {state.bill_logo_url ? (
              <AdminAction
                type="button"
                className="btn btn-ghost"
                icon="trash"
                showLabel
                label="Remove"
                disabled={busy}
                onClick={() => void remove()}
              />
            ) : null}
          </div>
          <label className="printer-map-tick bill-logo-switch">
            <input
              type="checkbox"
              checked={state.bill_logo_enabled}
              disabled={busy || !state.bill_logo_url}
              onChange={(e) =>
                void run(
                  () =>
                    api<BillLogoState>(url, {
                      method: "PATCH",
                      ...opsApi,
                      body: { bill_logo_enabled: e.target.checked },
                    }),
                  e.target.checked ? "Logo prints on bills from the next bill." : "Logo is off.",
                  "Could not save",
                )
              }
            />
            <span className="printer-map-tick-text">
              <span className="printer-map-tick-title">Show logo on bills</span>
              <span className="printer-map-tick-hint">
                {state.bill_logo_url ? "Needs the print app 1.2.7 or newer." : "Upload a logo first."}
              </span>
            </span>
          </label>
        </div>
      )}
      <p className="muted" role="status" style={{ marginTop: note ? "0.75rem" : 0 }}>
        {note}
      </p>
    </section>
  );
}
