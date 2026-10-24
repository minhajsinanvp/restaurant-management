"use client";

import { useId, useRef, useState } from "react";

import { DISCOUNT_REASONS } from "@/components/pos/ReasonSheet";
import { currencySymbol, moneyUnits } from "@/lib/money";
import {
  LINE_DISCOUNT_OFFLINE_MESSAGE,
  lineDiscountValueError,
  sanitizeDiscountInput,
  trimNumber,
  validateLineDiscount,
} from "@/lib/pos/lineDiscounts";
import type { QuickDiscount } from "@/lib/pos/quickBill";
import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { useOnline } from "@/lib/ui/useOnline";
import { useDialog } from "@/lib/useDialog";

const PERCENT_PRESETS = ["5", "10", "15", "20"];
const AMOUNT_PRESETS = ["10", "20", "50", "100"];

/**
 * Bill discount for a Quick bill cart (quick-bill.md § Discount and split pay): **% off** /
 * **₹ off**, quick values, the ticket's reasons + typed, and the new total before applying.
 * Same look as the ticket's item discount sheet (`ld-*`). The parent asks for the manager PIN
 * on Apply (`onApply`) and closes the sheet; errors from that come back in `error`.
 */
export function QuickDiscountSheet({
  current,
  subtotal,
  currency,
  money,
  preview,
  selfApproves,
  busy,
  error,
  onApply,
  onRemove,
  onClose,
}: {
  current: QuickDiscount | null;
  /** Σ item amounts the discount works on (before GST, no packing). */
  subtotal: string;
  currency: string;
  money: (v: string | number | null | undefined) => string;
  /** Discount money and new total for a draft (the device's estimate, like the tiles). */
  preview: (draft: Pick<QuickDiscount, "type" | "value">) => { discount: string; total: string };
  /** Owner / manager: no PIN. */
  selfApproves: boolean;
  busy: boolean;
  error: string | null;
  onApply: (discount: QuickDiscount) => void;
  onRemove: () => void;
  onClose: () => void;
}) {
  const titleId = useId();
  const valueId = useId();
  const reasonId = useId();
  const hintId = useId();
  const sheetRef = useRef<HTMLDivElement>(null);
  const valueRef = useRef<HTMLInputElement>(null);
  const online = useOnline();
  const symbol = currencySymbol(currency);

  const [type, setType] = useState<QuickDiscount["type"]>(current?.type ?? "percent");
  const [value, setValue] = useState(current ? trimNumber(current.value) : "");
  const [reason, setReason] = useState(current?.reason ?? "");

  useDialog(sheetRef, onClose, { initialFocus: valueRef, canClose: !busy });
  const backdrop = useBackdropDismiss(onClose, !busy);

  const invalid = validateLineDiscount({ type, value, reason });
  const valueOk = lineDiscountValueError(type, value) === null;
  const shown = valueOk ? preview({ type, value }) : null;
  const capped = type === "fixed" && valueOk && moneyUnits(value) > moneyUnits(subtotal);
  const unchanged =
    !!current &&
    current.type === type &&
    moneyUnits(current.value) === moneyUnits(value) &&
    current.reason.trim() === reason.trim();
  const amountPresets = AMOUNT_PRESETS.filter((v) => moneyUnits(v) < moneyUnits(subtotal));
  const hint = !online ? null : invalid ? invalid : unchanged ? "No change yet." : selfApproves ? null : "Needs a manager PIN.";

  function pickType(next: QuickDiscount["type"]) {
    if (busy || next === type) return;
    setType(next);
    // Percent and money values don't carry over; the bill's own value comes back on its tab.
    setValue(current && current.type === next ? trimNumber(current.value) : "");
  }

  function apply() {
    if (busy || !online || invalid || unchanged) return;
    onApply({ type, value, reason: reason.trim() });
  }

  return (
    <div className="variant-sheet-backdrop" role="presentation" {...backdrop}>
      <div
        ref={sheetRef}
        className="variant-sheet panel ld-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-busy={busy || undefined}
        tabIndex={-1}
      >
        <h2 id={titleId} className="ld-title">
          Discount
        </h2>
        <p className="muted ld-sub">Items {money(subtotal)} · before GST</p>

        {!online ? (
          <div className="tm-offline" role="status">
            {LINE_DISCOUNT_OFFLINE_MESSAGE}
          </div>
        ) : null}

        <div className="ld-tabs ld-tabs--two" role="group" aria-label="Discount type">
          {(
            [
              { id: "percent", short: "%", long: "Percent off" },
              { id: "fixed", short: symbol, long: "Amount off" },
            ] as const
          ).map((t) => (
            <button
              key={t.id}
              type="button"
              className={`pay-chip ld-tab${type === t.id ? " is-active" : ""}`}
              aria-pressed={type === t.id}
              disabled={busy}
              onClick={() => pickType(t.id)}
            >
              <span className="ld-tab__short">{t.short}</span> <span className="ld-tab__long">{t.long}</span>
            </button>
          ))}
        </div>

        <div className="ld-value">
          <label htmlFor={valueId} className="ld-label">
            {type === "percent" ? "Percent off" : `Amount off (${symbol})`}
          </label>
          <div className="ld-value-row">
            {type === "fixed" ? (
              <span className="ld-affix" aria-hidden="true">
                {symbol}
              </span>
            ) : null}
            <input
              ref={valueRef}
              id={valueId}
              className="ld-input"
              inputMode="decimal"
              autoComplete="off"
              placeholder={type === "percent" ? "10" : "50"}
              value={value}
              disabled={busy}
              onChange={(e) => setValue(sanitizeDiscountInput(e.target.value))}
            />
            {type === "percent" ? (
              <span className="ld-affix" aria-hidden="true">
                %
              </span>
            ) : null}
          </div>
          <div className="ld-quick" role="group" aria-label="Quick values">
            {(type === "percent" ? PERCENT_PRESETS : amountPresets).map((v) => (
              <button
                key={v}
                type="button"
                className="qty-chip ld-quick__chip"
                aria-pressed={value !== "" && moneyUnits(value) === moneyUnits(v)}
                disabled={busy}
                onClick={() => setValue(v)}
              >
                {type === "percent" ? `${v}%` : money(v)}
              </button>
            ))}
          </div>
        </div>

        <div className="ld-reason">
          <span className="ld-label" id={`${reasonId}-presets`}>
            Reason
          </span>
          <div className="disc-reason-chips" role="group" aria-labelledby={`${reasonId}-presets`}>
            {DISCOUNT_REASONS.map((r) => (
              <button
                key={r}
                type="button"
                className="disc-reason-chip"
                aria-pressed={reason === r}
                disabled={busy}
                onClick={() => setReason(r)}
              >
                {r}
              </button>
            ))}
          </div>
          <label htmlFor={reasonId} className="sr-only">
            Reason (at least 3 characters)
          </label>
          <input
            id={reasonId}
            className="ld-input ld-input--reason"
            placeholder="Or type a reason"
            value={reason}
            maxLength={255}
            disabled={busy}
            onChange={(e) => setReason(e.target.value)}
          />
        </div>

        <p className="ld-preview qd-preview" aria-live="polite">
          <span className="qd-preview__off">{shown ? `−${money(shown.discount)}` : "—"}</span>
          <span className="ld-preview__amounts">
            <span className="qd-preview__label">New total</span>
            <strong>{shown ? money(shown.total) : "—"}</strong>
          </span>
        </p>
        {capped ? <p className="muted ld-note">Capped at the items ({money(subtotal)}).</p> : null}

        {error ? (
          <div className="add-sheet-error" role="alert">
            {error}
          </div>
        ) : null}
        {hint && !error ? (
          <p id={hintId} className="add-sheet-reason ld-hint" role="status">
            {hint}
          </p>
        ) : null}

        <div className="ld-actions">
          {current ? (
            <button type="button" className="btn btn-danger" disabled={busy} onClick={onRemove}>
              Remove
            </button>
          ) : null}
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy || !online || !!invalid || unchanged}
            aria-describedby={hint && !error ? hintId : undefined}
            onClick={apply}
            data-dialog-primary
          >
            {busy ? "Checking…" : selfApproves ? "Apply" : "Apply · manager PIN"}
          </button>
        </div>
      </div>
    </div>
  );
}
