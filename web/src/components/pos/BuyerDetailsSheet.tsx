"use client";

import { FormEvent, useEffect, useId, useRef, useState } from "react";

import { api, ApiError } from "@/lib/pos/api";
import type { Invoice } from "@/lib/pos/types";
import { fieldErrorsFrom, gstinError, normalizeGstin } from "@/lib/shopProfile";
import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { useDialog } from "@/lib/useDialog";

type BuyerForm = {
  buyer_name: string;
  buyer_gstin: string;
  buyer_address: string;
  buyer_phone: string;
  /** "" = the restaurant's own state (normal). Set only when the service is performed elsewhere. */
  place_of_supply_state: string;
};

type TextField = Exclude<keyof BuyerForm, "place_of_supply_state">;

/** GST state codes (mirror of backend/apps/core/gst.py GST_STATES). */
const GST_STATES: [string, string][] = [
  ["01", "Jammu and Kashmir"], ["02", "Himachal Pradesh"], ["03", "Punjab"], ["04", "Chandigarh"],
  ["05", "Uttarakhand"], ["06", "Haryana"], ["07", "Delhi"], ["08", "Rajasthan"],
  ["09", "Uttar Pradesh"], ["10", "Bihar"], ["11", "Sikkim"], ["12", "Arunachal Pradesh"],
  ["13", "Nagaland"], ["14", "Manipur"], ["15", "Mizoram"], ["16", "Tripura"],
  ["17", "Meghalaya"], ["18", "Assam"], ["19", "West Bengal"], ["20", "Jharkhand"],
  ["21", "Odisha"], ["22", "Chhattisgarh"], ["23", "Madhya Pradesh"], ["24", "Gujarat"],
  ["26", "Dadra and Nagar Haveli and Daman and Diu"], ["27", "Maharashtra"], ["29", "Karnataka"],
  ["30", "Goa"], ["31", "Lakshadweep"], ["32", "Kerala"], ["33", "Tamil Nadu"],
  ["34", "Puducherry"], ["35", "Andaman and Nicobar Islands"], ["36", "Telangana"],
  ["37", "Andhra Pradesh"], ["38", "Ladakh"], ["97", "Other Territory"],
];

function fromInvoice(inv: Invoice): BuyerForm {
  return {
    buyer_name: inv.buyer_name || "",
    buyer_gstin: inv.buyer_gstin || "",
    buyer_address: inv.buyer_address || "",
    buyer_phone: inv.buyer_phone || "",
    place_of_supply_state: inv.place_of_supply_state || "",
  };
}

/**
 * Optional "Customer / GST details" for a B2B bill (billing.md § Buyer details).
 * Renders its own trigger button; the sheet calls POST /billing/invoices/<id>/buyer/.
 * Place of supply is the restaurant's state (IGST Act §12(4)) — a buyer GSTIN from another
 * state does NOT change it. IGST only when "service performed in another state" is set.
 */
export function BuyerDetailsButton({
  invoice,
  disabled = false,
  hideTrigger = false,
  openRequest = 0,
  onUpdated,
}: {
  invoice: Invoice;
  disabled?: boolean;
  /** No button of its own: the table bill opens the sheet from More (quick-bill.md § Table bill panel). */
  hideTrigger?: boolean;
  /** Bump to open the sheet (with `hideTrigger`). */
  openRequest?: number;
  onUpdated: (inv: Invoice) => void;
}) {
  const [open, setOpen] = useState(false);
  const seenRequest = useRef(openRequest);
  useEffect(() => {
    if (openRequest === seenRequest.current) return;
    seenRequest.current = openRequest;
    if (!disabled) setOpen(true);
  }, [openRequest, disabled]);
  const has = !!(invoice.buyer_name || invoice.buyer_gstin);
  return (
    <>
      {hideTrigger ? null : (
        <button
          type="button"
          className="btn btn-ghost"
          style={{ minHeight: 48, width: "100%", marginTop: "0.5rem" }}
          disabled={disabled}
          onClick={() => setOpen(true)}
        >
          {has
            ? `Customer: ${invoice.buyer_name || invoice.buyer_gstin}${invoice.buyer_gstin ? " (GST)" : ""}`
            : "Customer / GST details (optional)"}
        </button>
      )}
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
  const [advanced, setAdvanced] = useState(() => !!invoice.place_of_supply_state);
  useDialog(formRef, onClose, { initialFocus: firstRef, canClose: !busy });
  const backdrop = useBackdropDismiss(onClose, !busy);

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
    k: TextField,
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
        style={{ minHeight: 48, width: "100%" }}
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

  const hasSaved = !!(
    invoice.buyer_name ||
    invoice.buyer_gstin ||
    invoice.buyer_phone ||
    invoice.buyer_address ||
    invoice.place_of_supply_state
  );

  return (
    <div className="variant-sheet-backdrop" role="presentation" {...backdrop}>
      <form
        ref={formRef}
        className="variant-sheet panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onSubmit={onSubmit}
        noValidate
      >
        <h2 id={titleId} style={{ marginTop: 0 }}>
          Customer / GST details
        </h2>
        <p className="muted" style={{ marginTop: 0 }}>
          Optional. Add the customer&apos;s GSTIN for a business (B2B) bill — it prints on the
          tax invoice. Place of supply is this restaurant&apos;s state, so CGST + SGST apply even when
          the customer&apos;s GSTIN is from another state.
        </p>
        {input("buyer_name", "Name / business name")}
        {input("buyer_gstin", "GSTIN", { maxLength: 15, placeholder: "e.g. 29AAACM1234K1ZJ" })}
        {input("buyer_address", "Address")}
        {input("buyer_phone", "Phone", { inputMode: "tel", maxLength: 32 })}
        <details
          open={advanced}
          onToggle={(e) => setAdvanced((e.currentTarget as HTMLDetailsElement).open)}
          style={{ marginBottom: "0.6rem" }}
        >
          <summary style={{ minHeight: 48, display: "flex", alignItems: "center", cursor: "pointer" }}>
            Advanced: service performed in another state
          </summary>
          <div className="field" style={{ marginTop: "0.4rem" }}>
            <label htmlFor="buyer-place_of_supply_state">Place of supply</label>
            <select
              id="buyer-place_of_supply_state"
              value={form.place_of_supply_state}
              onChange={(e) => {
                const v = e.target.value;
                setForm((f) => ({ ...f, place_of_supply_state: v }));
                setErrors((er) => ({ ...er, place_of_supply_state: "" }));
              }}
              disabled={busy}
              aria-invalid={!!errors.place_of_supply_state}
              aria-describedby="buyer-pos-help"
              style={{ minHeight: 48, width: "100%" }}
            >
              <option value="">This restaurant&apos;s state (normal)</option>
              {GST_STATES.map(([code, name]) => (
                <option key={code} value={code}>
                  {code} · {name}
                </option>
              ))}
            </select>
            <p id="buyer-pos-help" className="muted" style={{ margin: "0.25rem 0 0", fontSize: "0.82rem" }}>
              Only for food served outside this state — e.g. outdoor catering at an event in another
              state. A different state charges IGST. Leave as normal for dine-in, takeaway and delivery.
            </p>
            {errors.place_of_supply_state ? (
              <p role="alert" style={{ color: "#b42318", margin: "0.25rem 0 0", fontSize: "0.82rem" }}>
                {errors.place_of_supply_state}
              </p>
            ) : null}
          </div>
        </details>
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
              style={{ minHeight: 48 }}
              disabled={busy}
              onClick={() =>
                void save({
                  buyer_name: "",
                  buyer_gstin: "",
                  buyer_address: "",
                  buyer_phone: "",
                  place_of_supply_state: "",
                })
              }
            >
              Remove details
            </button>
          ) : null}
          <button type="button" className="btn btn-ghost" style={{ minHeight: 48 }} onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" style={{ minHeight: 48 }} disabled={busy}>
            {busy ? "Saving…" : "Save"}
          </button>
        </div>
      </form>
    </div>
  );
}
