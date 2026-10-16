"use client";

import { DISCOUNT_REASONS } from "@/components/pos/ReasonSheet";

export type PricingType = "none" | "percent" | "fixed";

/** Discount / service-charge form for an open bill (ticket page). */
export function PricingBox({
  busy,
  discType,
  discValue,
  discReason,
  scType,
  scValue,
  onDiscType,
  onDiscValue,
  onDiscReason,
  onScType,
  onScValue,
  onApply,
}: {
  busy: boolean;
  discType: PricingType;
  discValue: string;
  discReason: string;
  scType: PricingType;
  scValue: string;
  onDiscType: (v: PricingType) => void;
  onDiscValue: (v: string) => void;
  onDiscReason: (v: string) => void;
  onScType: (v: PricingType) => void;
  onScValue: (v: string) => void;
  onApply: () => void;
}) {
  return (
    <div className="pricing-box">
      <p className="pricing-box__title">Discount / service</p>
      <div className="pricing-row">
        <label htmlFor="disc-type">Discount</label>
        <select
          id="disc-type"
          value={discType}
          disabled={busy}
          onChange={(e) => onDiscType(e.target.value as PricingType)}
        >
          <option value="none">None</option>
          <option value="percent">Percent %</option>
          <option value="fixed">Fixed amount</option>
        </select>
        {discType !== "none" ? (
          <input
            inputMode="decimal"
            value={discValue}
            disabled={busy}
            placeholder={discType === "percent" ? "10" : "50"}
            aria-label="Discount value"
            onChange={(e) => onDiscValue(e.target.value)}
          />
        ) : null}
      </div>
      {discType !== "none" ? (
        <div className="field" style={{ marginTop: "0.5rem", marginBottom: 0 }}>
          <label htmlFor="disc-reason">Reason</label>
          <div className="disc-reason-chips" role="group" aria-label="Preset discount reasons">
            {DISCOUNT_REASONS.map((r) => (
              <button
                key={r}
                type="button"
                className="disc-reason-chip"
                aria-pressed={discReason === r}
                disabled={busy}
                onClick={() => onDiscReason(r)}
              >
                {r}
              </button>
            ))}
          </div>
          <input
            id="disc-reason"
            value={discReason}
            disabled={busy}
            placeholder="Or type a reason"
            onChange={(e) => onDiscReason(e.target.value)}
          />
        </div>
      ) : null}
      <div className="pricing-row" style={{ marginTop: "0.55rem" }}>
        <label htmlFor="sc-type">Service</label>
        <select
          id="sc-type"
          value={scType}
          disabled={busy}
          onChange={(e) => onScType(e.target.value as PricingType)}
        >
          <option value="none">None</option>
          <option value="percent">Percent %</option>
          <option value="fixed">Fixed amount</option>
        </select>
        {scType !== "none" ? (
          <input
            inputMode="decimal"
            value={scValue}
            disabled={busy}
            placeholder={scType === "percent" ? "5" : "20"}
            aria-label="Service charge value"
            onChange={(e) => onScValue(e.target.value)}
          />
        ) : null}
      </div>
      <button
        type="button"
        className="btn btn-secondary"
        style={{ width: "100%", marginTop: "0.65rem" }}
        disabled={busy}
        onClick={onApply}
      >
        Apply pricing
      </button>
    </div>
  );
}
