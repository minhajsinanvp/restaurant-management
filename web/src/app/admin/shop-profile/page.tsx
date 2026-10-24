"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { CounterTokensPanel } from "@/components/admin/CounterTokensPanel";
import { ManagerPinPanel } from "@/components/admin/ManagerPinPanel";
import { PublicPagePanel } from "@/components/admin/PublicPagePanel";
import { TaxPricingPanel } from "@/components/admin/TaxPricingPanel";
import { api, ApiError } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { isManagerRole } from "@/lib/roles";
import {
  MISSING_LABELS,
  PAID_BILL_PRINT_CHOICES,
  fieldErrorsFrom,
  fssaiError,
  gstinError,
  normalizeGstin,
  pincodeError,
  unregisteredGstinError,
  upiVpaError,
  type PaidBillPrint,
  type ShopProfileField,
  type ShopSettings,
} from "@/lib/shopProfile";
import { tenantSlugFromHost } from "@/lib/tenantHost";

import "@/styles/shop-profile.css";

type Form = Record<ShopProfileField, string>;

const EMPTY: Form = {
  legal_name: "",
  gstin: "",
  fssai_license: "",
  tax_regime: "regular",
  state_code: "",
  address_line1: "",
  address_line2: "",
  city: "",
  pincode: "",
  phone: "",
  bill_footer: "",
  upi_vpa: "",
  upi_payee_name: "",
};

function toForm(s: ShopSettings): Form {
  const out = { ...EMPTY };
  (Object.keys(EMPTY) as ShopProfileField[]).forEach((k) => {
    out[k] = (s[k] as string) || "";
  });
  return out;
}

export default function ShopProfilePage() {
  const router = useRouter();
  const session = useAdminSession();
  const [settings, setSettings] = useState<ShopSettings | null>(null);
  const [form, setForm] = useState<Form>(EMPTY);
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});
  const [touched, setTouched] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // "Charge packing on parcel orders" (packing-charge.md) saves on its own, like waiters_can_bill.
  const [packingBusy, setPackingBusy] = useState(false);
  const [packingNote, setPackingNote] = useState<string | null>(null);
  const [packingError, setPackingError] = useState<string | null>(null);
  // "Bill printing" choice (quick-bill.md § Printing when a bill is paid), saves on its own.
  const [preBillBusy, setPreBillBusy] = useState(false);
  const [preBillNote, setPreBillNote] = useState<string | null>(null);
  const [preBillError, setPreBillError] = useState<string | null>(null);
  const canEdit = isManagerRole(session.user?.role);

  const load = useCallback(async () => {
    try {
      const data = await api<ShopSettings>("/tenant/settings/");
      setSettings(data);
      setForm(toForm(data));
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Could not load the shop profile");
    }
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  const clientErrors = useMemo(() => {
    const e: Record<string, string | null> = {
      gstin:
        gstinError(form.gstin, form.state_code || undefined) ||
        unregisteredGstinError(form.tax_regime, form.gstin),
      fssai_license: fssaiError(form.fssai_license),
      upi_vpa: upiVpaError(form.upi_vpa),
      pincode: pincodeError(form.pincode),
    };
    return e;
  }, [form]);

  const errorFor = (k: ShopProfileField) =>
    (touched[k] ? clientErrors[k] : null) || serverErrors[k] || null;

  function set(k: ShopProfileField, v: string) {
    setForm((f) => {
      const next = { ...f, [k]: v };
      // A full GSTIN fixes the state — fill it in for the owner.
      if (k === "gstin") {
        const g = normalizeGstin(v);
        if (g.length >= 2 && /^\d{2}$/.test(g.slice(0, 2)) && !f.state_code) {
          next.state_code = g.slice(0, 2);
        }
      }
      return next;
    });
    setServerErrors((s) => {
      if (!s[k]) return s;
      const copy = { ...s };
      delete copy[k];
      return copy;
    });
    setNote(null);
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(Object.fromEntries(Object.keys(EMPTY).map((k) => [k, true])));
    if (Object.values(clientErrors).some(Boolean)) {
      setError("Please fix the highlighted fields");
      return;
    }
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const body: Partial<Form> = {};
      (Object.keys(EMPTY) as ShopProfileField[]).forEach((k) => {
        if (!settings || form[k] !== ((settings[k] as string) || "")) body[k] = form[k];
      });
      if (Object.keys(body).length === 0) {
        setNote("Nothing to save");
        return;
      }
      const data = await api<ShopSettings>("/tenant/settings/", { method: "PATCH", body });
      setSettings(data);
      setForm(toForm(data));
      setServerErrors({});
      setNote("Saved — new bills will use these details");
    } catch (err) {
      if (err instanceof ApiError) {
        const fields = fieldErrorsFrom(err.details);
        setServerErrors(fields);
        setError(
          Object.keys(fields).length
            ? "Please fix the highlighted fields"
            : `${err.message}${err.requestId ? ` (ref ${err.requestId})` : ""}`,
        );
      } else {
        setError("Save failed — check your connection");
      }
    } finally {
      setBusy(false);
    }
  }

  async function togglePacking() {
    if (!settings || packingBusy) return;
    const next = !settings.packing_charge_enabled;
    setPackingBusy(true);
    setPackingError(null);
    setPackingNote(null);
    try {
      const data = await api<ShopSettings>("/tenant/settings/", {
        method: "PATCH",
        body: { packing_charge_enabled: next },
      });
      // Only the flag: unsaved edits in the profile form above stay as typed.
      setSettings((prev) => (prev ? { ...prev, packing_charge_enabled: data.packing_charge_enabled } : data));
      setPackingNote(
        data.packing_charge_enabled
          ? "On — new parcel bills add each item’s packing charge."
          : "Off — new bills have no packing charge.",
      );
    } catch (err) {
      setPackingError(err instanceof ApiError ? err.message : "Could not save — check your connection");
    } finally {
      setPackingBusy(false);
    }
  }

  async function savePaidBillPrint(next: PaidBillPrint) {
    if (!settings || preBillBusy || settings.paid_bill_print === next) return;
    setPreBillBusy(true);
    setPreBillError(null);
    setPreBillNote(null);
    try {
      const data = await api<ShopSettings>("/tenant/settings/", {
        method: "PATCH",
        body: { paid_bill_print: next },
      });
      // Only this choice: unsaved edits in the profile form above stay as typed.
      setSettings((prev) => (prev ? { ...prev, paid_bill_print: data.paid_bill_print } : data));
      setPreBillNote("Saved — applies to the next bill paid.");
    } catch (err) {
      setPreBillError(err instanceof ApiError ? err.message : "Could not save — check your connection");
    } finally {
      setPreBillBusy(false);
    }
  }

  const regimes = settings?.options.tax_regimes ?? [];
  const states = settings?.options.states ?? [];
  const missing = settings?.missing ?? [];
  const disabled = busy || !canEdit;

  const field = (
    k: ShopProfileField,
    label: string,
    opts: { placeholder?: string; hint?: string; inputMode?: "numeric" | "tel" | "email"; maxLength?: number; upper?: boolean } = {},
  ) => {
    const err = errorFor(k);
    const id = `sp-${k}`;
    return (
      <div className={`field${err ? " has-error" : ""}`}>
        <label htmlFor={id}>{label}</label>
        <input
          id={id}
          value={form[k]}
          onChange={(e) => set(k, opts.upper ? e.target.value.toUpperCase() : e.target.value)}
          onBlur={() => setTouched((t) => ({ ...t, [k]: true }))}
          placeholder={opts.placeholder}
          inputMode={opts.inputMode}
          maxLength={opts.maxLength}
          disabled={disabled}
          aria-invalid={!!err}
          aria-describedby={err ? `${id}-err` : opts.hint ? `${id}-hint` : undefined}
          autoComplete="off"
        />
        {err ? (
          <p className="sp-error" id={`${id}-err`} role="alert">
            {err}
          </p>
        ) : opts.hint ? (
          <p className="sp-hint" id={`${id}-hint`}>
            {opts.hint}
          </p>
        ) : null}
      </div>
    );
  };

  return (
    <>
      <p className="muted">
        These details print on every bill. Indian law (GST Rule 46 and FSSAI) needs your
        legal name, address, GSTIN and FSSAI licence number on each bill (no GSTIN if the
        shop is not GST registered). Bills already closed keep the details they were printed
        with.
      </p>
      {!canEdit && session.ready ? (
        <p className="muted">Only the owner or a manager can change the shop profile.</p>
      ) : null}
      {missing.length > 0 ? (
        <div className="sp-missing" role="status">
          <strong>Your bills are missing:</strong>{" "}
          {missing.map((m) => MISSING_LABELS[m] || m).join(", ")}
        </div>
      ) : null}
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}
      {note ? (
        <p className="muted" role="status">
          {note}
        </p>
      ) : null}

      {settings ? (
        <form onSubmit={onSubmit} className="sp-form" noValidate>
          <section className="panel">
            <h2>Business</h2>
            <div className="sp-grid">
              {field("legal_name", "Legal name (as on GST certificate)", {
                placeholder: settings.name,
                hint: `Shown above the bill. Trade name: ${settings.name}`,
              })}
              {field("phone", "Phone on bill", { inputMode: "tel", maxLength: 32 })}
            </div>
          </section>

          <section className="panel">
            <h2>GST &amp; FSSAI</h2>
            <fieldset className="sp-regimes" disabled={disabled}>
              <legend>Tax type</legend>
              {regimes.map((r) => (
                <label key={r.value} className={`sp-regime${form.tax_regime === r.value ? " is-on" : ""}`}>
                  <input
                    type="radio"
                    name="tax_regime"
                    value={r.value}
                    checked={form.tax_regime === r.value}
                    onChange={() => set("tax_regime", r.value)}
                  />
                  <span>
                    <strong>{r.label}</strong>
                    <span className="sp-hint">{r.help}</span>
                  </span>
                </label>
              ))}
            </fieldset>
            <div className="sp-grid">
              {field("gstin", "GSTIN", {
                placeholder: "32ABCDE1234F1Z9",
                maxLength: 15,
                upper: true,
                hint:
                  form.tax_regime === "unregistered"
                    ? "Leave blank: a shop that is not GST registered has no GSTIN."
                    : "15 characters. The first two digits are your state code.",
              })}
              <div className={`field${errorFor("state_code") ? " has-error" : ""}`}>
                <label htmlFor="sp-state_code">State</label>
                <select
                  id="sp-state_code"
                  value={form.state_code}
                  onChange={(e) => set("state_code", e.target.value)}
                  disabled={disabled}
                  aria-invalid={!!errorFor("state_code")}
                >
                  <option value="">Choose state…</option>
                  {states.map((s) => (
                    <option key={s.code} value={s.code}>
                      {s.code} · {s.name}
                    </option>
                  ))}
                </select>
                {errorFor("state_code") ? (
                  <p className="sp-error" role="alert">
                    {errorFor("state_code")}
                  </p>
                ) : null}
              </div>
              {field("fssai_license", "FSSAI licence number", {
                placeholder: "14 digits",
                inputMode: "numeric",
                maxLength: 14,
                hint: "Printed on every bill (mandatory since 2022).",
              })}
            </div>
          </section>

          <section className="panel">
            <h2>Address</h2>
            <div className="sp-grid">
              {field("address_line1", "Address line 1")}
              {field("address_line2", "Address line 2")}
              {field("city", "City / town")}
              {field("pincode", "PIN code", { inputMode: "numeric", maxLength: 6 })}
            </div>
          </section>

          <section className="panel">
            <h2>UPI payment QR</h2>
            <p className="sp-hint">
              When set, open bills show a UPI QR for the exact amount due. Staff still mark the
              payment as received.
            </p>
            <div className="sp-grid">
              {field("upi_vpa", "UPI ID (VPA)", { placeholder: "shopname@okaxis" })}
              {field("upi_payee_name", "Payee name", { placeholder: settings.name })}
            </div>
          </section>

          <section className="panel">
            <h2>Bill footer</h2>
            <div className="field">
              <label htmlFor="sp-bill_footer">Message at the bottom of the bill</label>
              <textarea
                id="sp-bill_footer"
                rows={2}
                maxLength={500}
                value={form.bill_footer}
                onChange={(e) => set("bill_footer", e.target.value)}
                placeholder="e.g. Thank you — visit again"
                aria-describedby="sp-bill_footer-hint"
                disabled={disabled}
              />
              <p id="sp-bill_footer-hint" className="muted">
                Optional. Leave it empty and the bill ends at the total.
              </p>
            </div>
          </section>

          {canEdit ? (
            <div className="sp-actions">
              <AdminAction
                type="submit"
                className="btn btn-primary"
                disabled={busy}
                icon="check"
                label={busy ? "Saving…" : "Save shop profile"}
                showLabel
              />
            </div>
          ) : null}
        </form>
      ) : !error ? (
        <p className="muted">Loading shop profile…</p>
      ) : null}

      {/* GST inside the menu prices (tax-profile.md); hidden on an older API without the setting. */}
      {settings && typeof settings.prices_include_tax === "boolean" ? (
        <TaxPricingPanel
          settings={settings}
          regime={settings.tax_regime}
          currency={settings.currency_code || "INR"}
          canEdit={canEdit}
          save={(body) => api<ShopSettings>("/tenant/settings/", { method: "PATCH", body })}
          onSaved={(saved) => setSettings((prev) => (prev ? { ...prev, ...saved } : prev))}
        />
      ) : null}

      {/* Hidden on an older API that doesn't know the setting. */}
      {settings && typeof settings.packing_charge_enabled === "boolean" ? (
        <section className="panel sp-packing" aria-labelledby="sp-packing-title">
          <h2 id="sp-packing-title">Parcel orders</h2>
          <label className={`sp-toggle${settings.packing_charge_enabled ? " is-on" : ""}`}>
            <input
              type="checkbox"
              checked={settings.packing_charge_enabled}
              disabled={!canEdit || packingBusy}
              onChange={() => void togglePacking()}
              aria-describedby="sp-packing-hint"
            />
            <span>
              <strong>Charge packing on parcel orders</strong>
              <span className="sp-hint" id="sp-packing-hint">
                Adds each item’s packing charge (set per item in Menu) to takeaway and parcel bills,
                taxed like the food. Show these charges on your menu board. Applies to new bills only.
              </span>
            </span>
          </label>
          {packingError ? (
            <p className="sp-error" role="alert">
              {packingError}
            </p>
          ) : packingNote ? (
            <p className="sp-hint" role="status">
              {packingNote}
            </p>
          ) : null}
        </section>
      ) : null}

      {/* Printing when a bill is paid (quick-bill.md); hidden on an older API without the setting. */}
      {settings?.paid_bill_print ? (
        <section className="panel sp-packing" aria-labelledby="sp-prebill-title">
          <h2 id="sp-prebill-title">Bill printing</h2>
          <fieldset className="sp-regimes" disabled={!canEdit || preBillBusy}>
            <legend>When a bill is paid</legend>
            {PAID_BILL_PRINT_CHOICES.map((c) => (
              <label key={c.value} className={`sp-regime${settings.paid_bill_print === c.value ? " is-on" : ""}`}>
                <input
                  type="radio"
                  name="paid_bill_print"
                  value={c.value}
                  checked={settings.paid_bill_print === c.value}
                  onChange={() => void savePaidBillPrint(c.value)}
                />
                <span>
                  <strong>{c.label}</strong>
                  <span className="sp-hint">{c.help}</span>
                </span>
              </label>
            ))}
          </fieldset>
          {preBillError ? (
            <p className="sp-error" role="alert">
              {preBillError}
            </p>
          ) : preBillNote ? (
            <p className="sp-hint" role="status">
              {preBillNote}
            </p>
          ) : null}
        </section>
      ) : null}

      {/* Manager PIN (manager-approval.md § Shop setting); hidden on an older API without it. */}
      {settings && typeof settings.manager_pin_required === "boolean" ? (
        <ManagerPinPanel
          settings={settings}
          actions={settings.options.manager_pin_actions ?? []}
          canEdit={canEdit}
          save={(body) => api<ShopSettings>("/tenant/settings/", { method: "PATCH", body })}
          onSaved={(saved) => setSettings((prev) => (prev ? { ...prev, ...saved } : prev))}
        />
      ) : null}

      {/* Takeaway token numbers (takeaway-tokens.md); hidden on an older API without the setting. */}
      {settings && typeof settings.tokens_enabled === "boolean" ? (
        <CounterTokensPanel
          settings={settings}
          canEdit={canEdit}
          save={(body) => api<ShopSettings>("/tenant/settings/", { method: "PATCH", body })}
          onSaved={(saved) => setSettings((prev) => (prev ? { ...prev, ...saved } : prev))}
        />
      ) : null}

      {/* Public landing page (shop-page.md); hidden on an older API without the setting. */}
      {settings?.public_page ? (
        <PublicPagePanel
          settings={settings.public_page}
          slug={session.slug ?? tenantSlugFromHost()}
          canEdit={canEdit}
          save={(body) => api<ShopSettings>("/tenant/settings/", { method: "PATCH", body })}
          onSaved={(page) => setSettings((prev) => (prev ? { ...prev, public_page: page } : prev))}
        />
      ) : null}
    </>
  );
}
