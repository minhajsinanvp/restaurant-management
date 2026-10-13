"use client";

import { FormEvent, useId, useRef, useState } from "react";

import { api, ApiError } from "@/lib/pos/api";
import type { Invoice } from "@/lib/pos/types";
import { fieldErrorsFrom, gstinError, normalizeGstin } from "@/lib/shopProfile";
import { useDialog } from "@/lib/useDialog";

type BuyerForm = {
  buyer_name: string;
  buyer_gstin: string;
  buyer_address: string;
  buyer_phone: string;
};

function fromInvoice(inv: Invoice): BuyerForm {
  return {
    buyer_name: inv.buyer_name || "",
    buyer_gstin: inv.buyer_gstin || "",
    buyer_address: inv.buyer_address || "",
    buyer_phone: inv.buyer_phone || "",
  };
}

/**
 * Optional "Customer / GST details" for a B2B bill (billing.md § Buyer details).
 * Renders its own trigger button; the sheet calls POST /billing/invoices/<id>/buyer/.
 * A buyer GSTIN from another state switches the bill to IGST on the server.
 */
export function BuyerDetailsButton({
  invoice,
  disabled = false,
  onUpdated,
}: {
  invoice: Invoice;
  disabled?: boolean;
  onUpdated: (inv: Invoice) => void;
}) {
  const [open, setOpen] = useState(false);
  const has = !!(invoice.buyer_name || invoice.buyer_gstin);
  return (
    <>
      <button
        type="button"
        className="btn btn-ghost"
        style={{ minHeight: 44, width: "100%", marginTop: "0.5rem" }}
        disabled={disabled}
        onClick={() => setOpen(true)}
      >
        {has
          ? `Customer: ${invoice.buyer_name || invoice.buyer_gstin}${invoice.buyer_gstin ? " (GST)" : ""}`
          : "Customer / GST details (optional)"}
      </button>
      {open ? (
        <BuyerDetailsSheet
          invoice={invoice}
          onClose={() => setOpen(false)}
          onSaved={(inv) => {
            onUpdated(inv);
            setOpen(false);
          }}
        />
      ) : null}
    </>
  );
}

function BuyerDetailsSheet({
  invoice,
  onClose,
  onSaved,
}: {
  invoice: Invoice;
  onClose: () => void;
  onSaved: (inv: Invoice) => void;
}) {
  const titleId = useId();
  const firstRef = useRef<HTMLInputElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const [form, setForm] = useState<BuyerForm>(() => fromInvoice(invoice));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useDialog(formRef, onClose, { initialFocus: firstRef, canClose: !busy });

  async function save(body: BuyerForm) {
    const g = gstinError(body.buyer_gstin);
    if (g) {
      setErrors({ buyer_gstin: g });
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const inv = await api<Invoice>(`/billing/invoices/${invoice.id}/buyer/`, {
        method: "POST",
        body: { ...body, buyer_gstin: normalizeGstin(body.buyer_gstin) },
      });
      onSaved(inv);
    } catch (err) {
      if (err instanceof ApiError) {
        const fields = fieldErrorsFrom(err.details);
        setErrors(fields);
        if (!Object.keys(fields).length) {
          setError(`${err.message}${err.requestId ? ` (ref ${err.requestId})` : ""}`);
        }
      } else {
        setError("Could not save — you may be offline. The bill can still be closed without it.");
      }
    } finally {
      setBusy(false);
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    void save(form);
  }

  const input = (
    k: keyof BuyerForm,
    label: string,
    extra: { inputMode?: "tel"; maxLength?: number; placeholder?: string } = {},
  ) => (
    <div className="field" style={{ marginBottom: "0.6rem" }}>
      <label htmlFor={`buyer-${k}`}>{label}</label>
      <input
        id={`buyer-${k}`}
        ref={k === "buyer_name" ? firstRef : undefined}
        value={form[k]}
        onChange={(e) => {
          const v = k === "buyer_gstin" ? e.target.value.toUpperCase() : e.target.value;
          setForm((f) => ({ ...f, [k]: v }));
          setErrors((er) => ({ ...er, [k]: "" }));
        }}
        disabled={busy}
        aria-invalid={!!errors[k]}
        style={{ minHeight: 44, width: "100%" }}
        autoComplete="off"
        {...extra}
      />
      {errors[k] ? (
        <p role="alert" style={{ color: "#b42318", margin: "0.25rem 0 0", fontSize: "0.82rem" }}>
          {errors[k]}
        </p>
      ) : null}
    </div>
  );

  const hasSaved = !!(invoice.buyer_name || invoice.buyer_gstin || invoice.buyer_phone || invoice.buyer_address);

  return (
    <div className="variant-sheet-backdrop" role="presentation" onClick={() => !busy && onClose()}>
      <form
        ref={formRef}
        className="variant-sheet panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onClick={(e) => e.stopPropagation()}
        onSubmit={onSubmit}
        noValidate
      >
        <h2 id={titleId} style={{ marginTop: 0 }}>
          Customer / GST details
        </h2>
        <p className="muted" style={{ marginTop: 0 }}>
          Optional. Add the customer&apos;s GSTIN for a business (B2B) bill — it prints on the
          tax invoice. A GSTIN from another state charges IGST instead of CGST + SGST.
        </p>
        {input("buyer_name", "Name / business name")}
        {input("buyer_gstin", "GSTIN", { maxLength: 15, placeholder: "e.g. 29AAACM1234K1ZJ" })}
        {input("buyer_address", "Address")}
        {input("buyer_phone", "Phone", { inputMode: "tel", maxLength: 32 })}
        {error ? (
          <div className="error" role="alert">
            {error}
          </div>
        ) : null}
        <div style={{ display: "flex", gap: "0.5rem", justifyContent: "flex-end", flexWrap: "wrap", marginTop: "0.75rem" }}>
          {hasSaved ? (
            <button
              type="button"
              className="btn btn-ghost"
              style={{ minHeight: 44 }}
              disabled={busy}
              onClick={() =>
                void save({ buyer_name: "", buyer_gstin: "", buyer_address: "", buyer_phone: "" })
              }
            >
              Remove details
            </button>
          ) : null}
          <button type="button" className="btn btn-ghost" style={{ minHeight: 44 }} onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" style={{ minHeight: 44 }} disabled={busy}>
            {busy ? "Saving…" : "Save"}
          </button>
        </div>
      </form>
    </div>
  );
}
