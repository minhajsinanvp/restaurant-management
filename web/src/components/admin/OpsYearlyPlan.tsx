"use client";

import { useEffect, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { api, ApiError } from "@/lib/admin/api";
import {
  addOneYearYmd,
  formatPlanDate,
  opsApi,
  opsTermLine,
  type OpsShop,
} from "@/lib/admin/opsShops";
import { todayYmd } from "@/lib/datetime";
import type { ConfirmOptions } from "@/lib/ui/useConfirmDialog";

/**
 * Superadmin → shop → Details → **Yearly plan** (ops-admin.md § Yearly plan, 2026-10-31):
 * when the shop was made active and when its next yearly payment is due. A reminder only,
 * the shop keeps working after the date. "Paid +1 year" moves the date one year on from the
 * old due date; the date box corrects it by hand. The shop owner doesn't see this.
 */
export function OpsYearlyPlan({
  shop,
  confirm,
  onSaved,
}: {
  shop: OpsShop;
  confirm: (opts: ConfirmOptions) => Promise<boolean>;
  onSaved: (row: OpsShop) => void;
}) {
  const [dateDraft, setDateDraft] = useState(shop.paid_until || "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    setDateDraft(shop.paid_until || "");
  }, [shop.paid_until]);

  async function patch(body: Record<string, unknown>, done: (row: OpsShop) => string) {
    setSaving(true);
    setError(null);
    setNote(null);
    try {
      const row = await api<OpsShop>(`/ops/tenants/${shop.id}/`, {
        method: "PATCH",
        ...opsApi,
        body,
      });
      onSaved(row);
      setNote(done(row));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save the yearly plan");
    } finally {
      setSaving(false);
    }
  }

  async function markPaid() {
    const from = shop.paid_until || null;
    const next = addOneYearYmd(from || todayYmd(shop.timezone || "Asia/Kolkata"));
    const ok = await confirm({
      title: `Mark ${shop.name} paid for one more year?`,
      body: from
        ? `Next payment moves from ${formatPlanDate(from)} to ${formatPlanDate(next)}. Do this once the money has come in.`
        : `Next payment will be ${formatPlanDate(next)}. Do this once the money has come in.`,
      confirmLabel: "Mark paid",
    });
    if (!ok) return;
    await patch({ renew_year: true, paid_until_was: from }, (row) =>
      `Saved. Next payment ${formatPlanDate(row.paid_until)}.`,
    );
  }

  if (shop.status === "trial") {
    return (
      <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="ops-yearly-head">
        <div className="admin-panel-head">
          <h2 id="ops-yearly-head">Yearly plan</h2>
          <p className="muted">
            On trial. When the client pays, set Status to active above and save: the trial
            ends and the next payment is set one year from that day.
          </p>
        </div>
      </section>
    );
  }

  const term = opsTermLine(shop);
  const active = shop.status === "active";
  const dateChanged = !!dateDraft && dateDraft !== (shop.paid_until || "");
  const due = shop.payment_due_in_days;
  const dueWords =
    due == null
      ? ""
      : due < 0
        ? `overdue ${-due} day${due === -1 ? "" : "s"}`
        : due === 0
          ? "due today"
          : `in ${due} day${due === 1 ? "" : "s"}`;

  return (
    <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="ops-yearly-head">
      <div className="admin-panel-head">
        <h2 id="ops-yearly-head">Yearly plan</h2>
        {active ? (
          <AdminAction
            type="button"
            className="btn btn-primary"
            icon="cash"
            label={saving ? "Saving…" : "Paid +1 year"}
            showLabel
            disabled={saving}
            onClick={() => void markPaid()}
          />
        ) : null}
        <p className="muted">
          A reminder of when to collect the next payment. The shop keeps working after the
          date. The shop owner doesn’t see this.
        </p>
      </div>
      {error ? <div className="error">{error}</div> : null}
      <dl className="ops-yearly-facts">
        <div>
          <dt>Active since</dt>
          <dd>{shop.active_since ? formatPlanDate(shop.active_since) : "Not recorded"}</dd>
        </div>
        <div>
          <dt>Next payment</dt>
          <dd data-tone={term.tone}>
            {shop.paid_until ? `${formatPlanDate(shop.paid_until)} · ${dueWords}` : term.text}
          </dd>
        </div>
      </dl>
      {active ? null : (
        <p className="muted" style={{ margin: "0 0 0.75rem" }}>
          This shop is {shop.status}. Set Status to active above to mark a year paid.
        </p>
      )}
      <div className="ops-yearly-date">
        <div className="field">
          <label htmlFor="ops-paid-until">Next payment date</label>
          <input
            id="ops-paid-until"
            type="date"
            value={dateDraft}
            onChange={(e) => setDateDraft(e.target.value)}
            disabled={saving}
          />
        </div>
        <AdminAction
          type="button"
          className="btn btn-secondary"
          icon="save"
          label="Save date"
          showLabel
          disabled={saving || !dateChanged}
          onClick={() =>
            void patch({ paid_until: dateDraft }, (row) =>
              `Saved. Next payment ${formatPlanDate(row.paid_until)}.`,
            )
          }
        />
      </div>
      {note ? (
        <p className="muted" role="status" style={{ margin: 0 }}>
          {note}
        </p>
      ) : null}
    </section>
  );
}
