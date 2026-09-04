"use client";

import {
  hasVariablePortions,
  portionOptions,
  type Portion,
  type PortionPricedItem,
} from "@/lib/portions";

type Props = {
  item: PortionPricedItem & { id: string };
  open: boolean;
  onClose: () => void;
  onPick: (portion: Portion, price: number) => void;
};

/** Modal to pick Full / ¾ / Half / ¼ when item has those prices set. */
export function PortionPicker({ item, open, onClose, onPick }: Props) {
  if (!open) return null;
  const options = portionOptions(item);
  if (!hasVariablePortions(item) && options.length === 1) {
    return null;
  }

  return (
    <div
      className="portion-picker-backdrop"
      role="presentation"
      onClick={onClose}
      onKeyDown={(e) => {
        if (e.key === "Escape") onClose();
      }}
    >
      <div
        className="portion-picker"
        role="dialog"
        aria-modal="true"
        aria-label={`Portion for ${item.name}`}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="portion-picker-head">
          <strong>{item.name}</strong>
          <button type="button" className="icon-btn" aria-label="Close" onClick={onClose}>
            <span className="material-symbols-outlined">close</span>
          </button>
        </div>
        <p className="portion-picker-hint">Choose plate size</p>
        <div className="portion-picker-options">
          {options.map((opt) => (
            <button
              key={opt.portion}
              type="button"
              className="portion-picker-opt"
              onClick={() => {
                onPick(opt.portion, opt.price);
                onClose();
              }}
            >
              <span className="portion-picker-opt-label">{opt.label}</span>
              <span className="portion-picker-opt-price">
                ₹{opt.price.toLocaleString("en-IN")}
              </span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
