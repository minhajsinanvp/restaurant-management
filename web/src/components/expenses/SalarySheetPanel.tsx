"use client";

import "@/styles/expenses.css";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { expenseErrorText } from "@/components/expenses/ExpenseBook";
import { formatDateTime } from "@/lib/datetime";
import {
  amountForApi,
  balanceTone,
  cleanAmountInput,
  fetchSalarySheet,
  monthLabel,
  monthlyAmountProblem,
  monthOf,
  saveMonthlySalary,
  shiftMonth,
  type ExpenseApi,
  type SalaryRow,
  type SalarySheet,
} from "@/lib/expenses";
import { formatCurrency } from "@/lib/money";

/**
 * Admin › Expenses › Salary sheet (owner; expenses.md § salary-sheet): Staff / Monthly / Paid /
 * Balance for a month. The monthly amount is edited in the row (PUT, empty = not set); every
 * Salary voucher of the month adds to Paid (advances too).
 */
export function SalarySheetPanel({
  client,
  today,
  payrollOn = false,
}: {
  client: ExpenseApi;
  today: string;
  /** Payroll module on: pay amounts are set there (payroll.md § Web). */
  payrollOn?: boolean;
}) {
  const thisMonth = monthOf(today);
  const [month, setMonth] = useState(thisMonth);
  const [sheet, setSheet] = useState<SalarySheet | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [rowError, setRowError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setSheet(await fetchSalarySheet(client, month));
      setError(null);
    } catch (err) {
      setError(expenseErrorText(err, "Could not load the salary sheet"));
    } finally {
      setLoading(false);
    }
  }, [client, month]);

  useEffect(() => {
    void load();
  }, [load]);

  // Focus the amount box when a row opens for editing.
  useEffect(() => {
    if (editing) document.getElementById(`exp-monthly-${editing}`)?.focus();
  }, [editing]);

  function startEdit(row: SalaryRow) {
    setEditing(row.staff.id);
    setDraft(row.monthly_amount ? String(Number(row.monthly_amount)) : "");
    setRowError(null);
    setNote(null);
  }

  async function saveRow(row: SalaryRow) {
    const problem = monthlyAmountProblem(draft);
    if (problem) {
      setRowError(problem);
      return;
    }
    setSaving(true);
    setRowError(null);
    try {
      await saveMonthlySalary(client, row.staff.id, draft.trim() ? amountForApi(draft) : null);
      setEditing(null);
      setNote(`Saved ${row.staff.name}'s monthly salary.`);
      await load();
    } catch (err) {
      setRowError(expenseErrorText(err, "Could not save the monthly salary"));
    } finally {
      setSaving(false);
    }
  }

  const cur = sheet?.currency_code || "INR";
  return (
    <div className="exp">
      <section className="exp-card" aria-labelledby="exp-sal-h">
        <div className="exp-toolbar" style={{ marginBottom: 10 }}>
          <h2 id="exp-sal-h" style={{ margin: 0, fontSize: "1.05rem" }}>
            Salary sheet · {monthLabel(month)}
          </h2>
          <div className="exp-month-pick" role="group" aria-label="Month">
            <button
              type="button"
              className="exp-link"
              aria-label="Previous month"
              disabled={loading || month <= shiftMonth(thisMonth, -12)}
              onClick={() => setMonth((m) => shiftMonth(m, -1))}
            >
              ‹
            </button>
            <output aria-live="polite">{monthLabel(month)}</output>
            <button
              type="button"
              className="exp-link"
              aria-label="Next month"
              disabled={loading || month >= shiftMonth(thisMonth, 1)}
              onClick={() => setMonth((m) => shiftMonth(m, 1))}
            >
              ›
            </button>
          </div>
        </div>
        {payrollOn ? (
          <p className="exp-hint" role="note">
            Pay amounts are set in Payroll.{" "}
            <Link href="/admin/payroll" className="exp-inline-link">
              Open Payroll
            </Link>
          </p>
        ) : null}
        {error ? (
          <div className="error" role="alert">
            {error}{" "}
            <button type="button" className="btn btn-ghost" onClick={() => void load()}>
              Try again
            </button>
          </div>
        ) : null}
        {loading && !sheet ? <p className="exp-hint">Loading salary sheet…</p> : null}
        {sheet && sheet.rows.length === 0 ? (
          <p className="exp-hint">No staff yet. Add staff in Admin › Staff, then set their monthly salary here.</p>
        ) : null}
        {sheet && sheet.rows.length ? (
          <div className="exp-table-wrap">
            <table className="exp-table">
              <thead>
                <tr>
                  <th scope="col">Staff</th>
                  <th scope="col" className="num">
                    Monthly
                  </th>
                  <th scope="col" className="num">
                    Paid
                  </th>
                  <th scope="col" className="num">
                    Balance
                  </th>
                </tr>
              </thead>
              <tbody>
                {sheet.rows.map((r) => {
                  const tone = balanceTone(r.balance);
                  const isEditing = editing === r.staff.id;
                  const inputId = `exp-monthly-${r.staff.id}`;
                  return (
                    <tr key={r.staff.id}>
                      <td>
                        {r.staff.name}
                        <span className="exp-staff-sub">
                          {r.staff.role}
                          {r.staff.is_active ? "" : " · left"}
                          {r.payments ? ` · ${r.payments} payment${r.payments === 1 ? "" : "s"}` : ""}
                          {r.last_paid_at ? ` · last ${formatDateTime(r.last_paid_at, "", { year: undefined })}` : ""}
                        </span>
                      </td>
                      <td className="num">
                        {isEditing ? (
                          <span className="exp-monthly">
                            <label htmlFor={inputId} className="sr-only">
                              Monthly salary for {r.staff.name}
                            </label>
                            <input
                              id={inputId}
                              className="exp-input"
                              inputMode="decimal"
                              value={draft}
                              placeholder="Not set"
                              aria-invalid={!!rowError}
                              onChange={(e) => setDraft(cleanAmountInput(e.target.value))}
                              onKeyDown={(e) => {
                                if (e.key === "Enter") void saveRow(r);
                                if (e.key === "Escape") setEditing(null);
                              }}
                            />
                            <button type="button" className="exp-link" disabled={saving} onClick={() => void saveRow(r)}>
                              {saving ? "Saving…" : "Save"}
                            </button>
                            <button type="button" className="exp-link" disabled={saving} onClick={() => setEditing(null)}>
                              Cancel
                            </button>
                          </span>
                        ) : (
                          <button
                            type="button"
                            className="exp-link"
                            onClick={() => startEdit(r)}
                            aria-label={`Edit monthly salary for ${r.staff.name}`}
                          >
                            {r.monthly_amount != null ? formatCurrency(r.monthly_amount, cur) : "Set amount"}
                          </button>
                        )}
                        {isEditing && rowError ? (
                          <div className="exp-msg is-error" role="alert">
                            {rowError}
                          </div>
                        ) : null}
                      </td>
                      <td className="num">{formatCurrency(r.paid, cur)}</td>
                      <td className={`num is-${tone}`}>
                        {r.balance != null ? formatCurrency(r.balance, cur) : "—"}
                        {tone === "over" ? <span className="exp-staff-sub">paid more</span> : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
              <tfoot>
                <tr>
                  <td>Total</td>
                  <td className="num">{formatCurrency(sheet.totals.monthly, cur)}</td>
                  <td className="num">{formatCurrency(sheet.totals.paid, cur)}</td>
                  <td className="num">{formatCurrency(sheet.totals.balance, cur)}</td>
                </tr>
              </tfoot>
            </table>
          </div>
        ) : null}
        {note ? (
          <p className="exp-msg is-ok" role="status">
            {note}
          </p>
        ) : null}
        <p className="exp-note">
          Every Salary voucher adds to “Paid” (advances too). Only the owner writes salary. Pay salary from the Book tab:
          pick Salary, the staff name and the month.
        </p>
      </section>
    </div>
  );
}
