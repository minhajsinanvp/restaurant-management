"use client";

import { useId } from "react";

import { moneyUnits } from "@/lib/money";
import { cashGivenChips, changeDue } from "@/lib/pos/quickBill";

/**
 * "Cash given" helper (quick-bill.md): note chips above the total plus a typed amount →
 * "Return ₹270". Display only — the payment is always the bill total.
 */
export function CashGiven({
  total,
  value,
  disabled,
  money,
  onChange,
}: {
  total: string;
  value: string;
  disabled?: boolean;
  money: (v: string | number | null | undefined) => string;
  onChange: (value: string) => void;
}) {
  const inputId = useId();
  const chips = cashGivenChips(total);
  const change = changeDue(total, value);
  const short = moneyUnits(value) > 0 && change === null ? moneyUnits(total) - moneyUnits(value) : 0;

  if (!(moneyUnits(total) > 0)) return null;

  return (
    <div className="cash-given" role="group" aria-label="Cash given">
      <div className="cash-given__row">
        <label htmlFor={inputId} className="cash-given__label">
          Cash given
        </label>
        {chips.map((c) => (
          <button
            key={c}
            type="button"
            className={`pay-chip cash-given__chip${moneyUnits(value) === moneyUnits(c) ? " is-active" : ""}`}
            aria-pressed={moneyUnits(value) === moneyUnits(c)}
            disabled={disabled}
            onClick={() => onChange(moneyUnits(value) === moneyUnits(c) ? "" : String(Number(c)))}
          >
            {money(c).replace(/\.00$/, "")}
          </button>
        ))}
        <input
          id={inputId}
          className="cash-given__input"
          inputMode="decimal"
          autoComplete="off"
          placeholder="Other"
          value={value}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value.replace(/[^\d.]/g, ""))}
        />
      </div>
      {change !== null ? (
        <p className="cash-given__change" role="status">
          Return <strong>{money(change)}</strong>
        </p>
      ) : short > 0 ? (
        <p className="cash-given__short" role="status">
          {money(short / 10000)} short
        </p>
      ) : null}
    </div>
  );
}
