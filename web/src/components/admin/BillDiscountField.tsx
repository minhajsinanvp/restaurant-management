"use client";

import type { DiscountMode } from "@/lib/discount";

type Props = {
  id: string;
  mode: DiscountMode;
  value: string;
  disabled?: boolean;
  /** Live ₹ / % mirror of the other unit */
  mirrorHint?: string;
  onModeChange: (mode: DiscountMode) => void;
  onChange: (value: string) => void;
};

export function BillDiscountField({
  id,
  mode,
  value,
  disabled,
  mirrorHint,
  onModeChange,
  onChange,
}: Props) {
  return (
    <div className="bill-discount-field">
      <div className="bill-discount-field-top">
        <span className="bill-discount-field-label">Discount</span>
        <div className="bill-discount-mode" role="group" aria-label="Discount unit">
          <button
            type="button"
            className={`bill-discount-mode-btn${mode === "percent" ? " is-active" : ""}`}
            disabled={disabled}
            onClick={() => onModeChange("percent")}
          >
            %
          </button>
          <button
            type="button"
            className={`bill-discount-mode-btn${mode === "amount" ? " is-active" : ""}`}
            disabled={disabled}
            onClick={() => onModeChange("amount")}
          >
            ₹
          </button>
        </div>
      </div>
      <div className="bill-discount-inline">
        <label htmlFor={id}>{mode === "percent" ? "Percent" : "Amount ₹"}</label>
        <div className="bill-discount-input-wrap">
          <input
            id={id}
            type="number"
            min={0}
            max={mode === "percent" ? 100 : undefined}
            step={mode === "percent" ? 0.5 : 1}
            inputMode="decimal"
            placeholder="0"
            value={value}
            disabled={disabled}
            onChange={(e) => onChange(e.target.value)}
          />
          {mirrorHint ? <span className="bill-discount-mirror">{mirrorHint}</span> : null}
        </div>
      </div>
    </div>
  );
}
