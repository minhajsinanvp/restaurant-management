"use client";

import { useId, useRef, useState } from "react";

import { moneyUnits } from "@/lib/money";
import { sanitizeDiscountInput } from "@/lib/pos/lineDiscounts";
import { splitCashChips, splitCashError, splitRest, type QuickSplit } from "@/lib/pos/quickBill";
import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { useDialog } from "@/lib/useDialog";

/**
 * Split pay (quick-bill.md § Discount and split pay): type the **cash** part, the rest goes on
 * **UPI** (or **Card**), one tap pays both and closes the bill. Used for a new cart, the bill
 * just printed and a bill from Unpaid bills; the parent sends it.
 */
export function SplitPaySheet({
  title,
  total,
  money,
  busy,
  error,
  onPay,
  onCancel,
}: {
  /** "Split pay", or "Split pay · Token 4" for an unpaid bill. */
  title: string;
  /** What is due now. */
  total: string;
  money: (v: string | number | null | undefined) => string;
  busy: boolean;
  error?: string | null;
  onPay: (split: QuickSplit) => void;
  onCancel: () => void;
}) {
  const titleId = useId();
  const cashId = useId();
  const hintId = useId();
  const sheetRef = useRef<HTMLDivElement>(null);
  const cashRef = useRef<HTMLInputElement>(null);
  const [cash, setCash] = useState("");
  const [rest, setRest] = useState<QuickSplit["rest"]>("upi");

  useDialog(sheetRef, onCancel, { initialFocus: cashRef, canClose: !busy });
  const backdrop = useBackdropDismiss(onCancel, !busy);

  const invalid = splitCashError(total, cash);
  const restAmount = splitRest(total, cash);
  const restLabel = rest === "upi" ? "UPI" : "Card";

  function pay() {
    if (busy || invalid) return;
    onPay({ cash, rest });
  }

  return (
    <div className="variant-sheet-backdrop" role="presentation" {...backdrop}>
      <div
        ref={sheetRef}
        className="variant-sheet panel ld-sheet split-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-busy={busy || undefined}
        tabIndex={-1}
      >
        <h2 id={titleId} className="ld-title">
          {title}
        </h2>
        <p className="settle-sheet__due">
          <span>Total</span> <strong>{money(total)}</strong>
        </p>

        <div className="split-row">
          <label htmlFor={cashId} className="split-row__label">
            Cash
          </label>
          <input
            ref={cashRef}
            id={cashId}
            className="ld-input split-row__input"
            inputMode="decimal"
            autoComplete="off"
            placeholder="0"
            value={cash}
            disabled={busy}
            aria-describedby={invalid && cash ? hintId : undefined}
            onChange={(e) => setCash(sanitizeDiscountInput(e.target.value))}
          />
        </div>
        <div className="ld-quick split-chips" role="group" aria-label="Quick cash amounts">
          {splitCashChips(total).map((v, i) => (
            <button
              key={v}
              type="button"
              className="qty-chip ld-quick__chip"
              aria-pressed={cash !== "" && moneyUnits(cash) === moneyUnits(v)}
              disabled={busy}
              onClick={() => setCash(v)}
            >
              {i === 0 ? `Half · ${money(v)}` : money(v)}
            </button>
          ))}
        </div>

        <div className="split-row">
          <div className="split-rest" role="group" aria-label="The rest goes on">
            {(["upi", "card"] as const).map((m) => (
              <button
                key={m}
                type="button"
                className={`pay-chip split-rest__btn${rest === m ? " is-active" : ""}`}
                aria-pressed={rest === m}
                disabled={busy}
                onClick={() => setRest(m)}
              >
                {m === "upi" ? "UPI" : "Card"}
              </button>
            ))}
          </div>
          <output className="split-row__rest" aria-live="polite">
            {money(restAmount)}
            <small>the rest</small>
          </output>
        </div>

        {error ? (
          <div className="add-sheet-error" role="alert">
            {error}
          </div>
        ) : invalid && cash ? (
          <p id={hintId} className="add-sheet-reason ld-hint" role="status">
            {invalid}
          </p>
        ) : null}

        <div className="ld-actions">
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={onCancel}>
            Cancel
          </button>
          <button
            type="button"
            className="btn btn-primary split-pay"
            disabled={busy || !!invalid}
            onClick={pay}
            data-dialog-primary
          >
            {busy ? "Saving…" : `Pay ${money(total)}`}
            {!invalid && !busy ? (
              <small>
                Cash {money(cash)} + {restLabel} {money(restAmount)}
              </small>
            ) : null}
          </button>
        </div>
      </div>
    </div>
  );
}
