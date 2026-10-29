"use client";

import { useEffect, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { api, ApiError } from "@/lib/admin/api";
import { opsApi } from "@/lib/admin/opsShops";

type ManagerPinState = { manager_pin_required: boolean; managers_with_pin: number };

const CHOICES = [
  {
    value: true,
    label: "Ask for a manager PIN",
    help: "A cashier or waiter needs an owner or manager to type their PIN to take items off a bill, give a discount or no charge, void or cancel what the kitchen got, throw away or lower the service charge of a printed bill, refund, reprint, open the cash drawer, or close the day with a cash difference.",
  },
  {
    value: false,
    label: "Don’t ask",
    help: "Staff do these themselves. Every action is still logged with who did it.",
  },
] as const;

/**
 * Superadmin → shop → **Manager PIN** (manager-approval.md § Shop setting): one switch for the
 * whole shop, superadmin only since 2026-10-30 (it was on Admin → Shop profile, with a tick per
 * action, before). Owners and managers never need the PIN. Loads and saves
 * `manager_pin_required` on `/ops/tenants/<id>/manager-pin/`.
 */
export function OpsManagerPin({ shopId }: { shopId: string }) {
  const [saved, setSaved] = useState<ManagerPinState | null>(null);
  const [draft, setDraft] = useState<boolean | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const url = `/ops/tenants/${shopId}/manager-pin/`;

  useEffect(() => {
    let cancelled = false;
    api<ManagerPinState>(url, opsApi)
      .then((data) => {
        if (cancelled) return;
        setSaved(data);
        setDraft(data.manager_pin_required);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "Could not load the manager PIN setting");
      });
    return () => {
      cancelled = true;
    };
  }, [url]);

  async function save() {
    if (draft === null) return;
    setSaving(true);
    setError(null);
    setNote(null);
    try {
      const data = await api<ManagerPinState>(url, {
        method: "PATCH",
        ...opsApi,
        body: { manager_pin_required: draft },
      });
      setSaved(data);
      setDraft(data.manager_pin_required);
      setNote(
        data.manager_pin_required
          ? "Saved. Cashiers and waiters are asked for a PIN from their next action."
          : "Saved. Nobody is asked for a PIN now.",
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save the manager PIN setting");
    } finally {
      setSaving(false);
    }
  }

  const dirty = draft !== null && saved !== null && draft !== saved.manager_pin_required;

  return (
    <section className="panel" aria-labelledby="ops-manager-pin-head">
      <div className="admin-panel-head">
        <h2 id="ops-manager-pin-head">Manager PIN</h2>
        <AdminAction
          type="button"
          className="btn btn-primary"
          icon="save"
          label={saving ? "Saving…" : "Save manager PIN"}
          showLabel
          disabled={saving || !dirty}
          onClick={() => void save()}
        />
        <p className="muted">Owners and managers never need it. The shop owner doesn’t see this switch.</p>
      </div>
      {error ? <div className="error">{error}</div> : null}
      {draft === null || !saved ? (
        error ? null : <p className="muted">Loading…</p>
      ) : (
        <>
          <fieldset disabled={saving} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
            <legend className="muted" style={{ padding: 0, marginBottom: "0.5rem" }}>
              For cashiers and waiters
            </legend>
            <ul className="lines">
              {CHOICES.map((c) => (
                <li key={String(c.value)}>
                  <label
                    style={{ display: "flex", gap: "0.75rem", alignItems: "flex-start", flex: "1 1 auto", cursor: "pointer" }}
                  >
                    <input
                      type="radio"
                      name={`ops-manager-pin-${shopId}`}
                      checked={draft === c.value}
                      onChange={() => setDraft(c.value)}
                      style={{ marginTop: "0.2rem" }}
                    />
                    <span style={{ display: "flex", flexDirection: "column" }}>
                      <strong>{c.label}</strong>
                      <span className="muted" style={{ fontSize: "0.85rem" }}>
                        {c.help}
                      </span>
                    </span>
                  </label>
                </li>
              ))}
            </ul>
          </fieldset>
          {draft && saved.managers_with_pin === 0 ? (
            <p className="error" role="status" style={{ marginTop: "0.75rem" }}>
              No owner or manager of this shop has set a PIN yet, so nobody can approve. They set it on their Account
              page.
            </p>
          ) : (
            <p className="muted" style={{ marginTop: "0.75rem" }}>
              {saved.managers_with_pin} owner{saved.managers_with_pin === 1 ? "" : "s"} / manager
              {saved.managers_with_pin === 1 ? "" : "s"} with a PIN set.
            </p>
          )}
        </>
      )}
      {note ? (
        <p className="muted" role="status" style={{ marginTop: "0.75rem" }}>
          {note}
        </p>
      ) : null}
    </section>
  );
}
