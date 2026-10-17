"use client";

import "@/styles/manager-pin.css";

import { useId, useRef, useState, type ReactNode } from "react";

import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { useDialog } from "@/lib/useDialog";

/** Preset reason codes for controlled actions (server requires a non-empty reason). */
export const VOID_REASONS = ["Wrong item", "Customer changed mind", "Kitchen error", "Duplicate entry", "Item unavailable"];
export const CANCEL_REASONS = ["Customer left", "Wrong table / order", "Duplicate order", "Kitchen cannot serve", "Test order"];
export const DISCOUNT_REASONS = ["Regular customer", "Staff meal", "Service recovery", "Promotion", "Manager goodwill"];
/** Complimentary / no charge (line-discounts.md): one dish or a whole bill on the house. */
export const NC_REASONS = ["Staff meal", "Owner's guest", "Guest complaint", "Kitchen error", "Tasting / promo"];
export const CASH_REASONS = ["Change float top-up", "Supplier payment", "Petty expense", "Owner withdrawal", "Bank deposit"];

/**
 * Bottom-sheet style reason picker: preset chips + free text. Calls `onConfirm(reason)`.
 * Works for POS (dark shell) and Admin; styles in styles/manager-pin.css.
 * Enter (in the text field or on the card) confirms once a reason is set; Esc goes back.
 */
export function ReasonSheet({
  title,
  children,
  reasons,
  confirmLabel,
  danger = false,
  busy = false,
  error,
  onConfirm,
  onCancel,
}: {
  title: string;
  children?: ReactNode;
  reasons: string[];
  confirmLabel: string;
  danger?: boolean;
  busy?: boolean;
  error?: string | null;
  onConfirm: (reason: string) => void;
  onCancel: () => void;
}) {
  const titleId = useId();
  const inputId = useId();
  const [reason, setReason] = useState("");
  const cardRef = useRef<HTMLDivElement>(null);
  useDialog(cardRef, onCancel, { canClose: !busy });
  const backdrop = useBackdropDismiss(onCancel, !busy);

  const trimmed = reason.trim();
  const valid = trimmed.length >= 3;

  return (
    <div className="mpin-backdrop" role="presentation" {...backdrop}>
      <div
        ref={cardRef}
        className="mpin-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
      >
        <h2 id={titleId} className="mpin-title">
          {title}
        </h2>
        {children ? <div className="mpin-desc">{children}</div> : null}
        <div className="mpin-reasons" role="group" aria-label="Preset reasons">
          {reasons.map((r) => (
            <button
              key={r}
              type="button"
              className="mpin-chip"
              aria-pressed={reason === r}
              onClick={() => setReason(r)}
            >
              {r}
            </button>
          ))}
        </div>
        <label htmlFor={inputId} className="mpin-sr">
          Reason
        </label>
        <input
          id={inputId}
          className="mpin-input"
          placeholder="Or type a reason"
          value={reason}
          maxLength={255}
          onChange={(e) => setReason(e.target.value)}
        />
        {error ? (
          <div className="mpin-status is-error" role="alert">
            {error}
          </div>
        ) : null}
        <div className="mpin-actions">
          <button type="button" className="mpin-btn is-ghost" onClick={onCancel} disabled={busy}>
            Back
          </button>
          <button
            type="button"
            className={`mpin-btn is-primary${danger ? " is-danger" : ""}`}
            onClick={() => onConfirm(trimmed)}
            disabled={busy || !valid}
            data-dialog-primary
          >
            {busy ? "Working…" : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
