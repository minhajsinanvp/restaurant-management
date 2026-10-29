"use client";

import { useEffect, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { api, ApiError } from "@/lib/admin/api";
import { opsApi } from "@/lib/admin/opsShops";

export type BillLook = "classic" | "khamang";
export type BillLookState = {
  bill_look: BillLook;
  bill_brand_line: boolean;
  bill_upi_qr: boolean;
  /** "WAITER  Anu" on bills when a staff member with the Waiter role took the order (default off). */
  bill_waiter_name: boolean;
};

type BillSwitch = "bill_brand_line" | "bill_upi_qr" | "bill_waiter_name";

export const BILL_LOOK_CHOICES: { value: BillLook; label: string; help: string }[] = [
  { value: "classic", label: "Classic", help: "Today's bill. BILL AMOUNT in big letters." },
  {
    value: "khamang",
    label: "Khamang style",
    help: "Big shop name and BILL, BILL NO / TABLE / DATE block, item names in capitals, big BILL AMOUNT, thank-you line.",
  },
];

const SWITCHES: { key: BillSwitch; label: string; help: string }[] = [
  { key: "bill_brand_line", label: "“Billing software: MeelMate” line", help: "Last line of every bill." },
  { key: "bill_upi_qr", label: "Scan to pay QR on bills", help: "UPI QR on bills printed before payment (needs the shop's UPI ID)." },
  {
    key: "bill_waiter_name",
    label: "Waiter name on bills",
    help: "Prints WAITER and the name when a staff member with the Waiter role took the order.",
  },
];

/** An older API without `bill_waiter_name` reads as off, so Save sends a real boolean. */
function withDefaults(data: Partial<BillLookState> & Pick<BillLookState, "bill_look">): BillLookState {
  return {
    bill_look: data.bill_look,
    bill_brand_line: data.bill_brand_line === true,
    bill_upi_qr: data.bill_upi_qr === true,
    bill_waiter_name: data.bill_waiter_name === true,
  };
}

const same = (a: BillLookState, b: BillLookState) =>
  a.bill_look === b.bill_look && SWITCHES.every((s) => a[s.key] === b[s.key]);

/**
 * Superadmin → shop → Printers → **Bill look** (receipt.md § Bill looks, 2026-10-29): Classic or
 * Khamang style, the MeelMate last line, the Scan to pay QR and the waiter's name (2026-10-30).
 * The shop owner doesn't see it.
 * Loads and saves on `/ops/tenants/<id>/bill-look/`; the print app and the browser bill follow
 * from the shop's next bill.
 */
export function OpsBillLook({ shopId }: { shopId: string }) {
  const [saved, setSaved] = useState<BillLookState | null>(null);
  const [draft, setDraft] = useState<BillLookState | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const url = `/ops/tenants/${shopId}/bill-look/`;

  useEffect(() => {
    let cancelled = false;
    api<BillLookState>(url, opsApi)
      .then((data) => {
        if (cancelled) return;
        const state = withDefaults(data);
        setSaved(state);
        setDraft(state);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "Could not load bill look");
      });
    return () => {
      cancelled = true;
    };
  }, [url]);

  async function save() {
    if (!draft) return;
    setSaving(true);
    setError(null);
    setNote(null);
    try {
      const data = withDefaults(await api<BillLookState>(url, { method: "PATCH", ...opsApi, body: draft }));
      setSaved(data);
      setDraft(data);
      setNote("Saved. Applies from the shop's next bill.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save bill look");
    } finally {
      setSaving(false);
    }
  }

  const dirty = !!draft && !!saved && !same(draft, saved);

  return (
    <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="ops-bill-look-head">
      <div className="admin-panel-head">
        <h2 id="ops-bill-look-head">Bill look</h2>
        <AdminAction
          type="button"
          className="btn btn-primary"
          icon="save"
          label={saving ? "Saving…" : "Save bill look"}
          showLabel
          disabled={saving || !dirty}
          onClick={() => void save()}
        />
        <p className="muted">How this shop’s bills look on paper. The shop owner doesn’t see this.</p>
      </div>
      {error ? <div className="error">{error}</div> : null}
      {!draft ? (
        error ? null : <p className="muted">Loading…</p>
      ) : (
        <fieldset disabled={saving} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
          <legend className="muted" style={{ padding: 0, marginBottom: "0.5rem" }}>
            Bill look
          </legend>
          <ul className="lines">
            {BILL_LOOK_CHOICES.map((c) => (
              <li key={c.value}>
                <label style={{ display: "flex", gap: "0.75rem", alignItems: "flex-start", flex: "1 1 auto", cursor: "pointer" }}>
                  <input
                    type="radio"
                    name={`ops-bill-look-${shopId}`}
                    value={c.value}
                    checked={draft.bill_look === c.value}
                    onChange={() => setDraft({ ...draft, bill_look: c.value })}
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
          <ul className="lines" style={{ marginTop: "0.75rem" }}>
            {SWITCHES.map((s) => (
              <li key={s.key}>
                <label style={{ display: "flex", gap: "0.75rem", alignItems: "flex-start", flex: "1 1 auto", cursor: "pointer" }}>
                  <input
                    type="checkbox"
                    name={s.key}
                    checked={draft[s.key]}
                    onChange={(e) => setDraft({ ...draft, [s.key]: e.target.checked })}
                    style={{ marginTop: "0.2rem" }}
                  />
                  <span style={{ display: "flex", flexDirection: "column" }}>
                    <strong>{s.label}</strong>
                    <span className="muted" style={{ fontSize: "0.85rem" }}>
                      {s.help}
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
