"use client";

import { useState } from "react";

import { ApiError } from "@/lib/admin/api";
import { taxPricingExample, type TaxRegime } from "@/lib/shopProfile";

export type TaxPricingSettings = { prices_include_tax?: boolean };

/**
 * Admin → Shop profile → **GST on menu prices** (tax-profile.md § Tax-inclusive prices). Same
 * pattern as "Parcel orders": the switch saves on change and sends only its own field, so
 * unsaved edits in the profile form stay as typed. Applies to new bills only.
 */
export function TaxPricingPanel({
  settings,
  regime,
  currency,
  canEdit,
  save,
  onSaved,
}: {
  settings: TaxPricingSettings;
  /** Saved regime: composition / unregistered shops collect no GST, so the switch changes nothing there. */
  regime: TaxRegime | undefined;
  currency: string;
  canEdit: boolean;
  /** `PATCH /tenant/settings/` with just this field; resolves to the saved settings. */
  save: (body: TaxPricingSettings) => Promise<TaxPricingSettings>;
  onSaved: (saved: TaxPricingSettings) => void;
}) {
  const inclusive = settings.prices_include_tax === true;
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function toggle() {
    if (busy || !canEdit) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const data = await save({ prices_include_tax: !inclusive });
      onSaved({ prices_include_tax: data.prices_include_tax });
      setNote(
        data.prices_include_tax
          ? "On — new bills take GST out of the menu price. Bills already open keep their old maths."
          : "Off — new bills add GST on top of the menu price. Bills already open keep their old maths.",
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save — check your connection");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel sp-packing" aria-labelledby="sp-taxincl-title">
      <h2 id="sp-taxincl-title">GST on menu prices</h2>
      <label className={`sp-toggle${inclusive ? " is-on" : ""}`}>
        <input
          type="checkbox"
          checked={inclusive}
          disabled={!canEdit || busy}
          onChange={() => void toggle()}
          aria-describedby="sp-taxincl-hint"
        />
        <span>
          <strong>Menu prices include GST</strong>
          <span className="sp-hint" id="sp-taxincl-hint">
            {taxPricingExample({ inclusive, regime, currency })} Applies to new bills only.
          </span>
        </span>
      </label>
      {error ? (
        <p className="sp-error" role="alert">
          {error}
        </p>
      ) : note ? (
        <p className="sp-hint" role="status">
          {note}
        </p>
      ) : null}
    </section>
  );
}
