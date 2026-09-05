"use client";

import { useMemo } from "react";

const DENOMS = [10, 20, 50, 100, 200, 500] as const;

function formatMoney(n: number) {
  return `₹${n.toLocaleString("en-IN")}`;
}

type Props = {
  billTotal: number;
  /** Empty string = skip tender (exact close). */
  cashGiven: string;
  onCashGivenChange: (value: string) => void;
  disabled?: boolean;
};

/** Optional cash tender + denomination chips + change / shortfall for bill close. */
export function CashTenderPanel({
  billTotal,
  cashGiven,
  onCashGivenChange,
  disabled,
}: Props) {
  const tendered = useMemo(() => {
    const raw = cashGiven.trim();
    if (!raw) return null;
    const n = Number(raw);
    if (!Number.isFinite(n) || n < 0) return null;
    return Math.floor(n);
  }, [cashGiven]);

  const change = tendered != null ? tendered - billTotal : null;
  const short = change != null && change < 0;

  function addDenom(n: number) {
    const cur = tendered ?? 0;
    onCashGivenChange(String(cur + n));
  }

  return (
    <div className="cash-tender">
      <div className="field">
        <label>Cash given (optional)</label>
        <input
          type="number"
          min={0}
          step={1}
          inputMode="numeric"
          placeholder="Leave blank for exact"
          value={cashGiven}
          disabled={disabled}
          onChange={(e) => onCashGivenChange(e.target.value)}
        />
      </div>
      <div className="cash-tender-denoms" role="group" aria-label="Add denomination">
        {DENOMS.map((n) => (
          <button
            key={n}
            type="button"
            className="btn btn-ghost btn-sm cash-tender-chip"
            disabled={disabled}
            onClick={() => addDenom(n)}
          >
            +{formatMoney(n)}
          </button>
        ))}
        <button
          type="button"
          className="btn btn-ghost btn-sm cash-tender-chip"
          disabled={disabled || billTotal <= 0}
          onClick={() => onCashGivenChange(String(billTotal))}
        >
          Exact
        </button>
        <button
          type="button"
          className="btn btn-ghost btn-sm cash-tender-chip"
          disabled={disabled || !cashGiven}
          onClick={() => onCashGivenChange("")}
        >
          Clear
        </button>
      </div>
      {tendered != null ? (
        <div
          className={`cash-tender-balance-card${short ? " is-short" : " is-ok"}`}
          role="status"
          aria-live="polite"
        >
          <span className="cash-tender-balance-label">
            {short ? "Short by" : "Change / balance"}
          </span>
          <strong className="cash-tender-balance-value mono">
            {short
              ? formatMoney(billTotal - tendered)
              : formatMoney(change ?? 0)}
          </strong>
        </div>
      ) : (
        <p className="meta-line cash-tender-hint">
          Optional — tap notes or type cash given to see change before closing.
        </p>
      )}
    </div>
  );
}

export function parseCashTendered(cashGiven: string): number | null {
  const raw = cashGiven.trim();
  if (!raw) return null;
  const n = Number(raw);
  if (!Number.isFinite(n) || n < 0) return null;
  return Math.floor(n);
}

export function cashTenderBlocksClose(billTotal: number, cashGiven: string): boolean {
  const t = parseCashTendered(cashGiven);
  if (t == null) return false;
  return t < billTotal;
}
