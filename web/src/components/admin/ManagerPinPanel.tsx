"use client";

import { useState } from "react";

import { ApiError } from "@/lib/admin/api";

export type ManagerPinAction = { value: string; label: string; help: string };

export type ManagerPinSettings = {
  manager_pin_required?: boolean;
  manager_pin_skip?: string[];
};

/**
 * Admin → Shop profile → **Manager PIN** (manager-approval.md § Shop setting). The switch turns
 * the PIN off for everything; with it on, each action can ask or not. Each change saves at
 * once (like "Parcel orders") and sends only these fields, so unsaved profile edits stay.
 * The skip list is kept while the switch is off.
 */
export function ManagerPinPanel({
  settings,
  actions,
  canEdit,
  save,
  onSaved,
}: {
  settings: ManagerPinSettings;
  /** `options.manager_pin_actions` from the API, in display order. */
  actions: ManagerPinAction[];
  canEdit: boolean;
  /** `PATCH /tenant/settings/` with just these fields; resolves to the saved settings. */
  save: (body: ManagerPinSettings) => Promise<ManagerPinSettings>;
  onSaved: (saved: ManagerPinSettings) => void;
}) {
  const on = settings.manager_pin_required !== false;
  const skip = settings.manager_pin_skip ?? [];
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function send(body: ManagerPinSettings, done: (saved: ManagerPinSettings) => string) {
    if (busy || !canEdit) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const data = await save(body);
      const saved = {
        manager_pin_required: data.manager_pin_required,
        manager_pin_skip: data.manager_pin_skip ?? [],
      };
      onSaved(saved);
      setNote(done(saved));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save — check your connection");
    } finally {
      setBusy(false);
    }
  }

  function toggleAll() {
    void send({ manager_pin_required: !on }, (saved) =>
      saved.manager_pin_required === false
        ? "Saved — no action asks for a PIN now. Everything is still logged with who did it."
        : "Saved — the PIN is asked again for the ticked actions.",
    );
  }

  function toggleAction(action: ManagerPinAction) {
    const asks = !skip.includes(action.value);
    const next = asks ? [...skip, action.value] : skip.filter((v) => v !== action.value);
    void send({ manager_pin_skip: next }, () =>
      asks ? `Saved — “${action.label}” no longer asks for a PIN.` : `Saved — “${action.label}” asks for a PIN.`,
    );
  }

  return (
    <section className="panel sp-packing sp-pin" aria-labelledby="sp-pin-title">
      <h2 id="sp-pin-title">Manager PIN</h2>
      <label className={`sp-toggle${on ? " is-on" : ""}`}>
        <input
          type="checkbox"
          checked={on}
          disabled={!canEdit || busy}
          onChange={toggleAll}
          aria-describedby="sp-pin-hint"
        />
        <span>
          <strong>Ask for a manager PIN</strong>
          <span className="sp-hint" id="sp-pin-hint">
            When a cashier or waiter does one of the actions below, a manager types their PIN on
            the device. Owners and managers never need it. Managers set their PIN on their Account
            page. Every action is logged with who did it, PIN or not.
          </span>
        </span>
      </label>

      {on && actions.length ? (
        <fieldset className="sp-regimes sp-pin__actions" disabled={!canEdit || busy}>
          <legend>Ask for these</legend>
          {actions.map((a) => {
            const asks = !skip.includes(a.value);
            return (
              <label key={a.value} className={`sp-regime${asks ? " is-on" : ""}`}>
                <input type="checkbox" checked={asks} onChange={() => toggleAction(a)} />
                <span>
                  <strong>{a.label}</strong>
                  <span className="sp-hint">{a.help}</span>
                </span>
              </label>
            );
          })}
        </fieldset>
      ) : null}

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
