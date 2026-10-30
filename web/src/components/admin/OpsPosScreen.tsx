"use client";

import { useEffect, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { api, ApiError } from "@/lib/admin/api";
import { opsApi } from "@/lib/admin/opsShops";

type PosScreenState = { pos_top_sellers: boolean };

const CHOICES = [
  {
    value: true,
    label: "Show Top sellers",
    help: "A ★ Top sellers button with the 24 most-sold items of the last 30 days. Counter and the table / token ticket open on it once at least 4 items have sold.",
  },
  {
    value: false,
    label: "Hide Top sellers",
    help: "No ★ Top sellers button. Counter and the ticket always open on All, the full menu.",
  },
] as const;

/**
 * Superadmin → shop → **POS screen** (quick-bill.md § Short codes and top sellers, 2026-10-30):
 * the ★ Top sellers chip on or off for the whole shop. The shop owner doesn't see it. Loads and
 * saves `pos_top_sellers` on `/ops/tenants/<id>/pos-screen/`.
 */
export function OpsPosScreen({ shopId }: { shopId: string }) {
  const [saved, setSaved] = useState<PosScreenState | null>(null);
  const [draft, setDraft] = useState<boolean | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const url = `/ops/tenants/${shopId}/pos-screen/`;

  useEffect(() => {
    let cancelled = false;
    api<PosScreenState>(url, opsApi)
      .then((data) => {
        if (cancelled) return;
        setSaved(data);
        setDraft(data.pos_top_sellers);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "Could not load the POS screen settings");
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
      const data = await api<PosScreenState>(url, {
        method: "PATCH",
        ...opsApi,
        body: { pos_top_sellers: draft },
      });
      setSaved(data);
      setDraft(data.pos_top_sellers);
      setNote(
        data.pos_top_sellers
          ? "Saved. The ★ Top sellers button comes back when the shop next opens the POS."
          : "Saved. The ★ Top sellers button goes away when the shop next opens the POS.",
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save the POS screen settings");
    } finally {
      setSaving(false);
    }
  }

  const dirty = draft !== null && saved !== null && draft !== saved.pos_top_sellers;

  return (
    <section className="panel" aria-labelledby="ops-pos-screen-head">
      <div className="admin-panel-head">
        <h2 id="ops-pos-screen-head">POS screen</h2>
        <AdminAction
          type="button"
          className="btn btn-primary"
          icon="save"
          label={saving ? "Saving…" : "Save POS screen"}
          showLabel
          disabled={saving || !dirty}
          onClick={() => void save()}
        />
        <p className="muted">What the shop’s billing screen shows. The shop owner doesn’t see this.</p>
      </div>
      {error ? <div className="error">{error}</div> : null}
      {draft === null ? (
        error ? null : <p className="muted">Loading…</p>
      ) : (
        <fieldset disabled={saving} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
          <legend className="muted" style={{ padding: 0, marginBottom: "0.5rem" }}>
            Top sellers on POS
          </legend>
          <ul className="lines">
            {CHOICES.map((c) => (
              <li key={String(c.value)}>
                <label
                  style={{ display: "flex", gap: "0.75rem", alignItems: "flex-start", flex: "1 1 auto", cursor: "pointer" }}
                >
                  <input
                    type="radio"
                    name={`ops-pos-top-sellers-${shopId}`}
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
      )}
      {note ? (
        <p className="muted" role="status" style={{ marginTop: "0.75rem" }}>
          {note}
        </p>
      ) : null}
    </section>
  );
}
