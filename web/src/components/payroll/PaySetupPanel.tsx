"use client";

import "@/styles/expenses.css";
import "@/styles/payroll.css";

import { useCallback, useEffect, useState } from "react";

import { DatePicker } from "@/components/DateRangePicker";
import { expenseErrorText } from "@/components/expenses/ExpenseBook";
import { ConfirmSheet } from "@/components/pos/ConfirmSheet";
import { formatBusinessDate } from "@/lib/datetime";
import { amountForApi, cleanAmountInput } from "@/lib/expenses";
import {
  deleteRate,
  fetchPayStaff,
  firstOfMonth,
  PAY_TYPES,
  PAY_UNIT,
  payLabel,
  rateProblem,
  saveRate,
  type PayRateRow,
  type PayrollApi,
  type PayStaffList,
  type PayStaffRow,
  type PayType,
} from "@/lib/payroll";

type Draft = { type: PayType; amount: string; from: string };

function trimAmount(a: string | null | undefined): string {
  if (!a) return "";
  return a.includes(".") ? a.replace(/\.?0+$/, "") : a;
}

function draftFor(row: PayStaffRow, today: string): Draft {
  return {
    type: row.current?.pay_type ?? "monthly",
    amount: trimAmount(row.current?.amount ?? row.legacy_monthly),
    from: firstOfMonth(today),
  };
}

/**
 * Admin › Payroll › Pay setup (payroll.md § Web): one row per staff member (with or without a
 * login): Monthly / Daily / Hourly, amount, From date (default the 1st of this month), Save;
 * the pay history under it with a remove ✕.
 */
export function PaySetupPanel({ client, focusStaffId }: { client: PayrollApi; focusStaffId?: string | null }) {
  const [data, setData] = useState<PayStaffList | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [rowBusy, setRowBusy] = useState<string | null>(null);
  const [rowMsg, setRowMsg] = useState<Record<string, { text: string; tone: "ok" | "error" }>>({});
  const [removing, setRemoving] = useState<{ row: PayStaffRow; rate: PayRateRow } | null>(null);
  const [removeBusy, setRemoveBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const list = await fetchPayStaff(client);
      setData(list);
      setDrafts((old) => {
        const next: Record<string, Draft> = {};
        for (const r of list.rows) next[r.staff.id] = old[r.staff.id] ?? draftFor(r, list.today);
        return next;
      });
      setError(null);
    } catch (err) {
      setError(expenseErrorText(err, "Could not load the staff list"));
    } finally {
      setLoading(false);
    }
  }, [client]);

  useEffect(() => {
    void load();
  }, [load]);

  // "Set pay" from the sheet: bring that row into view and put the cursor in its amount.
  useEffect(() => {
    if (!focusStaffId || !data) return;
    const el = document.getElementById(`pay-amount-${focusStaffId}`);
    el?.scrollIntoView({ block: "center" });
    el?.focus();
  }, [focusStaffId, data]);

  const cur = data?.currency_code || "INR";

  function setDraft(id: string, patch: Partial<Draft>) {
    setDrafts((d) => ({ ...d, [id]: { ...d[id], ...patch } }));
    setRowMsg((m) => {
      const next = { ...m };
      delete next[id];
      return next;
    });
  }

  async function save(row: PayStaffRow) {
    const d = drafts[row.staff.id];
    if (!d) return;
    const problem = rateProblem(d.amount);
    if (problem) {
      setRowMsg((m) => ({ ...m, [row.staff.id]: { text: problem, tone: "error" } }));
      return;
    }
    setRowBusy(row.staff.id);
    try {
      const saved = await saveRate(client, {
        staff_id: row.staff.id,
        pay_type: d.type,
        amount: amountForApi(d.amount),
        ...(d.from ? { effective_from: d.from } : {}),
      });
      setRowMsg((m) => ({
        ...m,
        [row.staff.id]: {
          text: `Saved: ${payLabel(saved, cur)} from ${formatBusinessDate(saved.effective_from)}.`,
          tone: "ok",
        },
      }));
      await load();
    } catch (err) {
      setRowMsg((m) => ({ ...m, [row.staff.id]: { text: expenseErrorText(err, "Could not save the pay"), tone: "error" } }));
    } finally {
      setRowBusy(null);
    }
  }

  async function doRemove() {
    if (!removing) return;
    setRemoveBusy(true);
    try {
      await deleteRate(client, removing.rate.id);
      setRowMsg((m) => ({ ...m, [removing.row.staff.id]: { text: "Removed.", tone: "ok" } }));
      setRemoving(null);
      await load();
    } catch (err) {
      setRowMsg((m) => ({
        ...m,
        [removing.row.staff.id]: { text: expenseErrorText(err, "Could not remove it"), tone: "error" },
      }));
      setRemoving(null);
    } finally {
      setRemoveBusy(false);
    }
  }

  return (
    <div className="exp pay">
      <section className="exp-card" aria-labelledby="pay-setup-h">
        <h2 id="pay-setup-h" className="pay-title">
          Pay setup
        </h2>
        <p className="exp-hint" style={{ marginTop: 0 }}>
          Monthly pay is the same every month (no attendance needed). Daily and hourly pay count the days and hours
          from Attendance. A new amount starts from its From date; older months keep the old amount.
        </p>
        {error ? (
          <div className="error" role="alert">
            {error}{" "}
            <button type="button" className="btn btn-ghost" onClick={() => void load()}>
              Try again
            </button>
          </div>
        ) : null}
        {loading && !data ? <p className="exp-hint">Loading staff…</p> : null}
        {data && data.rows.length === 0 ? (
          <p className="exp-hint">No staff yet. Add cooks, cleaners and other staff in Admin › Staff.</p>
        ) : null}
        {data && data.rows.length ? (
          <ul className="pay-setup-list" aria-label="Pay for each staff member">
            {data.rows.map((row) => {
              const id = row.staff.id;
              const d = drafts[id] ?? draftFor(row, data.today);
              const busy = rowBusy === id;
              const m = rowMsg[id];
              const current = payLabel(row.current, cur);
              return (
                <li key={id} className={`pay-setup-row${focusStaffId === id ? " is-focus" : ""}`}>
                  <div className="pay-setup-who">
                    <span className="pay-staff-name">{row.staff.name}</span>
                    <span className="exp-staff-sub">
                      {row.staff.job_title || row.staff.role}
                      {!row.staff.can_sign_in ? (
                        <>
                          {" "}
                          <span className="pay-pill">No login</span>
                        </>
                      ) : null}
                    </span>
                    <span className="exp-staff-sub">
                      {current
                        ? `Now: ${current} from ${formatBusinessDate(row.current?.effective_from)}`
                        : row.legacy_monthly
                          ? `Now: ${payLabel({ pay_type: "monthly", amount: row.legacy_monthly }, cur)} (set in Expenses)`
                          : "No pay set yet"}
                    </span>
                  </div>
                  <div className="pay-setup-form">
                    <div className="pay-field">
                      <label className="exp-label" htmlFor={`pay-type-${id}`}>
                        Pay
                      </label>
                      <select
                        id={`pay-type-${id}`}
                        className="exp-input"
                        value={d.type}
                        onChange={(e) => setDraft(id, { type: e.target.value as PayType })}
                      >
                        {PAY_TYPES.map((t) => (
                          <option key={t.id} value={t.id}>
                            {t.label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="pay-field">
                      <label className="exp-label" htmlFor={`pay-amount-${id}`}>
                        Amount per {PAY_UNIT[d.type]}
                      </label>
                      <input
                        id={`pay-amount-${id}`}
                        className="exp-input"
                        inputMode="decimal"
                        autoComplete="off"
                        value={d.amount}
                        placeholder="0"
                        aria-invalid={m?.tone === "error"}
                        onChange={(e) => setDraft(id, { amount: cleanAmountInput(e.target.value) })}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") void save(row);
                        }}
                      />
                    </div>
                    <div className="pay-field">
                      <span className="exp-label" id={`pay-from-${id}`}>
                        From
                      </span>
                      <DatePicker
                        value={d.from}
                        onChange={(v) => setDraft(id, { from: v })}
                        allowFuture
                        quick={["today"]}
                        labelledBy={`pay-from-${id}`}
                      />
                    </div>
                    <button
                      type="button"
                      className="exp-link pay-primary pay-save"
                      disabled={busy}
                      onClick={() => void save(row)}
                    >
                      {busy ? "Saving…" : "Save"}
                    </button>
                  </div>
                  {m ? (
                    <p className={`exp-msg is-${m.tone}`} role={m.tone === "error" ? "alert" : "status"}>
                      {m.text}
                    </p>
                  ) : null}
                  {row.history.length ? (
                    <ul className="pay-history" aria-label={`Pay history for ${row.staff.name}`}>
                      {row.history.map((h) => (
                        <li key={h.id}>
                          <span>
                            {payLabel(h, cur)} from {formatBusinessDate(h.effective_from)}
                            {row.current?.id === h.id ? " · now" : ""}
                            {h.created_by ? ` · by ${h.created_by}` : ""}
                          </span>
                          <button
                            type="button"
                            className="pay-x"
                            aria-label={`Remove ${payLabel(h, cur)} from ${formatBusinessDate(h.effective_from)}`}
                            onClick={() => setRemoving({ row, rate: h })}
                          >
                            ✕
                          </button>
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </li>
              );
            })}
          </ul>
        ) : null}
      </section>

      {removing ? (
        <ConfirmSheet
          title="Remove this pay?"
          confirmLabel="Remove"
          cancelLabel="Keep"
          danger
          busy={removeBusy}
          onConfirm={() => void doRemove()}
          onCancel={() => setRemoving(null)}
        >
          <p style={{ margin: 0 }}>
            {removing.row.staff.name}: {payLabel(removing.rate, cur)} from{" "}
            {formatBusinessDate(removing.rate.effective_from)}. Months from that date use the pay before it.
          </p>
        </ConfirmSheet>
      ) : null}
    </div>
  );
}
