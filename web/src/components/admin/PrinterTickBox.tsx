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
  /**
   * `row` (default): full-row checkbox with the hint under the title (KOT sections).
   * `chip`: a pill (Superadmin printer cards, like the print app); the hint and note stay the
   * checkbox's description for screen readers and show as the tooltip.
   */
  variant?: "row" | "chip";
  onChange: (checked: boolean) => void;
};

/**
 * A checkbox with a ≥ 44px tap target for the printer map and KOT sections: the title is the
 * accessible name, the hint (and note) its description.
 */
export function PrinterTickBox({ id, title, hint, note, checked, disabled, variant = "row", onChange }: Props) {
  const described = [hint ? `${id}-hint` : "", note ? `${id}-note` : ""].filter(Boolean).join(" ");
  const chip = variant === "chip";
  const textClass = chip ? "printer-map-sr" : undefined;
  return (
    <label
      className={[
        chip ? "printer-map-tick printer-map-chip-tick" : "printer-map-tick",
        checked ? "is-on" : "",
        disabled ? "is-disabled" : "",
      ].filter(Boolean).join(" ")}
      title={chip && typeof hint === "string" ? hint : undefined}
    >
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
          <span id={`${id}-hint`} className={textClass || "printer-map-tick-hint"}>
            {hint}
          </span>
        ) : null}
        {note ? (
          <span id={`${id}-note`} className={textClass || "printer-map-tick-note"}>
            {note}
          </span>
        ) : null}
      </span>
    </label>
  );
}
