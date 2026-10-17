"use client";

import { type FormEvent, useState } from "react";

import { ApiError } from "@/lib/admin/api";
import { tokenMaxError, tokenMaxInput, tokenMaxValue, tokenSettingsMessage } from "@/lib/pos/tokens";
import { fieldErrorsFrom } from "@/lib/shopProfile";

export type TokenSettings = { tokens_enabled?: boolean; token_max?: number };

/**
 * Admin → Shop profile → **Counter tokens** (takeaway-tokens.md § Setting). Same pattern as
 * "Parcel orders": the "Token numbers" toggle saves on change; "Restart after" (`token_max`,
 * 0 = never) saves with its own button after inline validation (0 or 9..9999). Only the token
 * fields are sent, so unsaved edits in the profile form stay as typed.
 */
export function CounterTokensPanel({
  settings,
  canEdit,
  save,
  onSaved,
}: {
  settings: TokenSettings;
  canEdit: boolean;
  /** `PATCH /tenant/settings/` with just these fields; resolves to the saved settings. */
  save: (body: TokenSettings) => Promise<TokenSettings>;
  /** Apply the saved token fields to the page. */
  onSaved: (saved: TokenSettings) => void;
}) {
  const enabled = settings.tokens_enabled === true;
  const [toggleBusy, setToggleBusy] = useState(false);
  const [maxRaw, setMaxRaw] = useState(() => tokenMaxInput(settings));
  const [maxTouched, setMaxTouched] = useState(false);
  const [maxBusy, setMaxBusy] = useState(false);
  const [maxServerError, setMaxServerError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const maxClientError = tokenMaxError(maxRaw);
  const maxErr = (maxTouched ? maxClientError : null) || maxServerError;

  function applySaved(data: TokenSettings) {
    const saved = { tokens_enabled: data.tokens_enabled, token_max: data.token_max };
    onSaved(saved);
    setNote(tokenSettingsMessage(saved));
    return saved;
  }

  function failMessage(err: unknown): string {
    return err instanceof ApiError ? err.message : "Could not save — check your connection";
  }

  async function toggle() {
    if (toggleBusy || !canEdit) return;
    setToggleBusy(true);
    setError(null);
    setNote(null);
    try {
      applySaved(await save({ tokens_enabled: !enabled }));
    } catch (err) {
      setError(failMessage(err));
    } finally {
      setToggleBusy(false);
    }
  }

  async function saveMax(e: FormEvent) {
    e.preventDefault();
    if (maxBusy || !canEdit) return;
    setMaxTouched(true);
    setError(null);
    setNote(null);
    if (maxClientError) return;
    const value = tokenMaxValue(maxRaw);
    if (value === settings.token_max) {
      setNote("Nothing to save");
      return;
    }
    setMaxBusy(true);
    try {
      const saved = applySaved(await save({ token_max: value }));
      setMaxRaw(tokenMaxInput(saved));
      setMaxTouched(false);
    } catch (err) {
      const fields = err instanceof ApiError ? fieldErrorsFrom(err.details) : {};
      if (fields.token_max) setMaxServerError(fields.token_max);
      else setError(failMessage(err));
    } finally {
      setMaxBusy(false);
    }
  }

  return (
    <section className="panel sp-packing sp-tokens" aria-labelledby="sp-tokens-title">
      <h2 id="sp-tokens-title">Counter tokens</h2>
      <label className={`sp-toggle${enabled ? " is-on" : ""}`}>
        <input
          type="checkbox"
          checked={enabled}
          disabled={!canEdit || toggleBusy}
          onChange={() => void toggle()}
          aria-describedby="sp-tokens-hint"
        />
        <span>
          <strong>Token numbers</strong>
          <span className="sp-hint" id="sp-tokens-hint">
            Every takeaway order gets a short number (Token 1, 2, 3…) on the kitchen slip, kitchen
            screen, POS and bill, so you can call it out. Starts at 1 each business day. Dine-in
            orders never get one.
          </span>
        </span>
      </label>

      <form className="sp-token-max" onSubmit={(e) => void saveMax(e)} noValidate>
        <div className={`field${maxErr ? " has-error" : ""}`}>
          <label htmlFor="sp-token_max">Restart after</label>
          <div className="sp-token-max__row">
            <input
              id="sp-token_max"
              type="text"
              inputMode="numeric"
              pattern="[0-9]*"
              maxLength={5}
              autoComplete="off"
              value={maxRaw}
              onChange={(e) => {
                setMaxRaw(e.target.value.trim());
                setMaxServerError(null);
                setNote(null);
              }}
              onBlur={() => setMaxTouched(true)}
              disabled={!canEdit || maxBusy}
              aria-invalid={!!maxErr}
              aria-describedby={maxErr ? "sp-token_max-err" : "sp-token_max-hint"}
            />
            {canEdit ? (
              <button type="submit" className="btn btn-secondary" disabled={maxBusy}>
                {maxBusy ? "Saving…" : "Save"}
              </button>
            ) : null}
          </div>
          {maxErr ? (
            <p className="sp-error" id="sp-token_max-err" role="alert">
              {maxErr}
            </p>
          ) : (
            <p className="sp-hint" id="sp-token_max-hint">
              After this number the next token is 1 again, the same day. 0 = never restart. Use 0
              or 9 to 9999 (999 suits most counters).
            </p>
          )}
        </div>
      </form>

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
