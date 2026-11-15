"use client";

import { useId, useRef, useState } from "react";

import { api } from "@/lib/pos/api";
import {
  contactBody,
  contactFrom,
  contactText,
  hasContact,
  PARCEL_NAME_MAX,
  phoneError,
  telHref,
  type HasContact,
  type ParcelContact,
} from "@/lib/pos/parcelContact";
import type { Order } from "@/lib/pos/types";
import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { useDialog } from "@/lib/useDialog";

/**
 * Name + Phone inputs for a takeaway (takeaway-tokens.md § Parcel contact). Both optional;
 * the phone shows its problem under the row once the cashier leaves the field.
 */
export function ParcelContactFields({
  value,
  disabled,
  onChange,
  compact,
}: {
  value: ParcelContact;
  disabled?: boolean;
  onChange: (next: ParcelContact) => void;
  /** One thin row (Counter); the sheet stacks them with labels. */
  compact?: boolean;
}) {
  const id = useId();
  const [touched, setTouched] = useState(false);
  const problem = touched ? phoneError(value.phone) : null;
  return (
    <div className={`pc-fields${compact ? " is-compact" : ""}`} role="group" aria-label="Parcel customer">
      <label className="pc-field">
        <span className={compact ? "sr-only" : "pc-field__label"}>Customer name</span>
        <input
          className="input"
          type="text"
          autoComplete="off"
          placeholder="Name"
          maxLength={PARCEL_NAME_MAX}
          value={value.name}
          disabled={disabled}
          onChange={(e) => onChange({ ...value, name: e.target.value })}
        />
      </label>
      <label className="pc-field">
        <span className={compact ? "sr-only" : "pc-field__label"}>Phone</span>
        <input
          className="input"
          type="tel"
          inputMode="tel"
          autoComplete="off"
          placeholder="Phone"
          maxLength={20}
          value={value.phone}
          disabled={disabled}
          aria-invalid={problem ? true : undefined}
          aria-describedby={problem ? `${id}-err` : undefined}
          onBlur={() => setTouched(true)}
          onChange={(e) => onChange({ ...value, phone: e.target.value })}
        />
      </label>
      {problem ? (
        <p id={`${id}-err`} className="pc-fields__error" role="alert">
          {problem}
        </p>
      ) : null}
    </div>
  );
}

/** "Rahul · 📞 98470 12345": the phone is a call link (a tap on a phone / tablet rings it). */
export function ParcelContactLine({ contact, className }: { contact: HasContact; className?: string }) {
  if (!hasContact(contact)) return null;
  const name = (contact.parcel_name ?? "").trim();
  const phone = (contact.parcel_phone ?? "").trim();
  const href = telHref(phone);
  return (
    <span className={`pc-line${className ? ` ${className}` : ""}`}>
      {name ? <span className="pc-line__name">{name}</span> : null}
      {name && phone ? <span aria-hidden="true"> · </span> : null}
      {phone && href ? (
        <a className="pc-line__tel" href={href} aria-label={`Call ${name || "customer"} on ${phone}`}>
          <span aria-hidden="true">📞 </span>
          {phone}
        </a>
      ) : null}
    </span>
  );
}

/**
 * Ticket's "Customer" sheet: set or clear the takeaway's name + phone
 * (`POST /orders/<id>/contact/`, online only).
 */
export function ParcelContactSheet({
  order,
  onClose,
  onSaved,
}: {
  order: Order;
  onClose: () => void;
  onSaved: (order: Order, message: string) => void;
}) {
  const sheetRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const [draft, setDraft] = useState<ParcelContact>(() => contactFrom(order));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useDialog(sheetRef, onClose, { canClose: !busy });
  const backdrop = useBackdropDismiss(onClose, !busy);

  const before = contactBody(contactFrom(order));
  const after = contactBody(draft);
  const unchanged = before.parcel_name === after.parcel_name && before.parcel_phone === after.parcel_phone;
  const problem = phoneError(draft.phone);

  async function save() {
    if (busy || unchanged || problem) return;
    setBusy(true);
    setError(null);
    try {
      const saved = await api<Order>(`/orders/${order.id}/contact/`, { method: "POST", body: after });
      const text = contactText(saved);
      onSaved(saved, text ? `Customer: ${text}` : "Customer name and phone removed");
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : "Could not save. Check the connection and try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="variant-sheet-backdrop" role="presentation" {...backdrop}>
      <div
        ref={sheetRef}
        className="variant-sheet panel pc-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-busy={busy || undefined}
        tabIndex={-1}
      >
        <h2 id={titleId} className="kn-sheet__title">
          Parcel customer
        </h2>
        <p className="muted kn-sheet__sub">Prints under the token. Use it to call when the parcel is ready.</p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
        >
          <ParcelContactFields value={draft} disabled={busy} onChange={setDraft} />
          {error ? (
            <div className="add-sheet-error" role="alert">
              {error}
            </div>
          ) : null}
          <div className="kn-sheet__actions">
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={onClose}>
              Cancel
            </button>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={busy || unchanged || Boolean(problem)}
              data-dialog-primary
            >
              {busy ? "Saving…" : "Save"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
