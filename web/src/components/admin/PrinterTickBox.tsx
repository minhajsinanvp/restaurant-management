"use client";

import type { ReactNode } from "react";

type Props = {
  /** Unique DOM id; the title / hint / note get `-title`, `-hint`, `-note`. */
  id: string;
  title: ReactNode;
  hint?: ReactNode;
  /** Short inline note under the hint, e.g. "Moved from kitchen-pc". */
  note?: ReactNode;
  checked: boolean;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
};

/**
 * A full-row checkbox (≥ 44px tap target) for the printer map and KOT sections: the title is
 * the accessible name, the hint (and note) its description.
 */
export function PrinterTickBox({ id, title, hint, note, checked, disabled, onChange }: Props) {
  const described = [hint ? `${id}-hint` : "", note ? `${id}-note` : ""].filter(Boolean).join(" ");
  return (
    <label className={`printer-map-tick${disabled ? " is-disabled" : ""}`}>
      <input
        id={id}
        type="checkbox"
        checked={checked}
        disabled={disabled}
        aria-labelledby={`${id}-title`}
        aria-describedby={described || undefined}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span className="printer-map-tick-text">
        <span id={`${id}-title`} className="printer-map-tick-title">
          {title}
        </span>
        {hint ? (
          <span id={`${id}-hint`} className="printer-map-tick-hint">
            {hint}
          </span>
        ) : null}
        {note ? (
          <span id={`${id}-note`} className="printer-map-tick-note">
            {note}
          </span>
        ) : null}
      </span>
    </label>
  );
}
