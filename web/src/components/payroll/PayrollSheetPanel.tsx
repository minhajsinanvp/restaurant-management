"use client";

import "@/styles/expenses.css";
import "@/styles/payroll.css";

import { FormEvent, useCallback, useEffect, useId, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { expenseErrorText } from "@/components/expenses/ExpenseBook";
import { VoucherSlip } from "@/components/expenses/VoucherSlip";
import { PayslipSheet } from "@/components/payroll/PayslipSheet";
import { ConfirmSheet } from "@/components/pos/ConfirmSheet";
import { PromptSheet } from "@/components/pos/PromptSheet";
import { apiDownload } from "@/lib/admin/api";
import { readStatementPaper, saveStatementPaper, type StatementPaper } from "@/lib/admin/salesStatement";
import { formatDateTime } from "@/lib/datetime";
import { saveBlob } from "@/lib/download";
import {
  amountForApi,
  cleanAmountInput,
  shouldBrowserPrint,
  voucherPrintNote,
  type ExpenseMethod,
  type Voucher,
} from "@/lib/expenses";
import {
  ADJ_NOTE_MAX,
  addAdjustment,
  adjustmentLabel,
  adjustmentNoteProblem,
  basisLabel,
  buildPayBody,
  canStepMonth,
  defaultPayAmount,
  deleteAdjustment,
  fetchPayslip,
  fetchSheet,
  lockMonth,
  PAY_NOTE_MAX,
  payAmountProblem,
  payLabel,
  payMoney,
  payrollCsvName,
  paySalary,
  sheetPath,
  shortMonth,
  stepMonth,
  toPayLabel,
  unlockMonth,
  unlockReasonProblem,
  UNLOCK_REASON_MAX,
  voucherFromPayment,
  type PayAdjustment,
  type PayKind,
  type PayrollApi,
  type PayrollSheet,
  type Payslip,
  type SheetRow,
} from "@/lib/payroll";

type Msg = { text: string; tone: "ok" | "error" } | null;

function StaffCell({ row }: { row: SheetRow }) {
  const s = row.staff;
  return (
    <>
      <span className="pay-staff-name">{s.name}</span>
      <span className="exp-staff-sub">
        {s.job_title || s.role}
        {s.is_active ? "" : " · left"}
        {!s.can_sign_in ? (
          <>
            {" "}
            <span className="pay-pill">No login</span>
          </>
        ) : null}
      </span>
    </>
  );
}

/**
 * Admin › Payroll › Salary sheet (payroll.md § Web): month stepper, Lock / Unlock, CSV, one row
 * per staff member with Pay / + Bonus or cut / Payslip, totals. Paying makes a salary entry in
 * the Expenses book and prints its voucher like Expenses does.
 */
export function PayrollSheetPanel({
  client,
  shopName,
  givenBy,
  onSetPay,
}: {
  client: PayrollApi;
  shopName: string;
  givenBy: string;
  /** "Set pay" on a row: open Pay setup at that staff member. */
  onSetPay: (staffId: string) => void;
}) {
  const formId = useId();
  const [thisMonth, setThisMonth] = useState("");
  const [month, setMonth] = useState("");
  const [sheet, setSheet] = useState<PayrollSheet | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<Msg>(null);
  const [csvBusy, setCsvBusy] = useState(false);
  const [lockAsk, setLockAsk] = useState<"lock" | "unlock" | null>(null);
  const [lockBusy, setLockBusy] = useState(false);
  const [lockError, setLockError] = useState<string | null>(null);

  // Pay dialog
  const [payRow, setPayRow] = useState<SheetRow | null>(null);
  const [payAmount, setPayAmount] = useState("");
  const [payMethod, setPayMethod] = useState<ExpenseMethod>("cash");
  const [payKind, setPayKind] = useState<PayKind>("salary");
  const [payNote, setPayNote] = useState("");
  const [payUuid, setPayUuid] = useState("");
  const [payBusy, setPayBusy] = useState(false);
  const [payError, setPayError] = useState<string | null>(null);
  const [voucher, setVoucher] = useState<{ voucher: Voucher; printable: boolean } | null>(null);
  const [printNonce, setPrintNonce] = useState(0);

  // Bonus / cut dialog
  const [adjRow, setAdjRow] = useState<SheetRow | null>(null);
  const [adjKind, setAdjKind] = useState<PayAdjustment["kind"]>("bonus");
  const [adjAmount, setAdjAmount] = useState("");
  const [adjNote, setAdjNote] = useState("");
  const [adjBusy, setAdjBusy] = useState(false);
  const [adjError, setAdjError] = useState<string | null>(null);
  const [removeAdj, setRemoveAdj] = useState<{ row: SheetRow; adj: PayAdjustment } | null>(null);
  const [removeBusy, setRemoveBusy] = useState(false);

  // Payslip preview
  const [slip, setSlip] = useState<Payslip | null>(null);
  const [slipBusy, setSlipBusy] = useState<string | null>(null);
  const [paper, setPaper] = useState<StatementPaper>("80mm");

  const load = useCallback(
    async (quiet = false) => {
      if (!quiet) setLoading(true);
      try {
        const data = await fetchSheet(client, month);
        setSheet(data);
        if (!month) {
          setThisMonth(data.month);
          setMonth(data.month);
        }
        setError(null);
      } catch (err) {
        setError(expenseErrorText(err, "Could not load the salary sheet"));
      } finally {
        setLoading(false);
      }
    },
    [client, month],
  );

  useEffect(() => {
    void load();
  }, [load]);

  // Cursor in the amount box when the Pay or Bonus / cut drawer opens.
  useEffect(() => {
    if (!payRow && !adjRow) return;
    const t = window.setTimeout(() => {
      document.getElementById(payRow ? `${formId}-amount` : `${formId}-adj-amount`)?.focus();
    }, 30);
    return () => window.clearTimeout(t);
  }, [payRow, adjRow, formId]);

  // Browser print of the voucher once it is on screen.
  useEffect(() => {
    if (!printNonce) return;
    const t = window.setTimeout(() => window.print(), 60);
    return () => window.clearTimeout(t);
  }, [printNonce]);

  const cur = sheet?.currency_code || "INR";
  const locked = !!sheet?.locked;
  const label = month ? shortMonth(month) : "";

  function go(delta: number) {
    setSlip(null);
    setMsg(null);
    setMonth((m) => stepMonth(m, delta));
  }

  async function downloadCsv() {
    if (!month) return;
    setCsvBusy(true);
    setMsg(null);
    try {
      const file = await apiDownload(sheetPath(month, true));
      saveBlob(file.blob, file.filename || payrollCsvName(month));
    } catch (err) {
      setMsg({ text: expenseErrorText(err, "Could not download the CSV"), tone: "error" });
    } finally {
      setCsvBusy(false);
    }
  }

  async function doLock() {
    setLockBusy(true);
    setLockError(null);
    try {
      setSheet(await lockMonth(client, month));
      setLockAsk(null);
      setMsg({ text: `${label} is locked. Paying the balance still works.`, tone: "ok" });
    } catch (err) {
      setLockError(expenseErrorText(err, "Could not lock the month"));
    } finally {
      setLockBusy(false);
    }
  }

  async function doUnlock(reason: string) {
    setLockBusy(true);
    setLockError(null);
    try {
      setSheet(await unlockMonth(client, month, reason));
      setLockAsk(null);
      setMsg({ text: `${label} is open again.`, tone: "ok" });
    } catch (err) {
      setLockError(expenseErrorText(err, "Could not unlock the month"));
    } finally {
      setLockBusy(false);
    }
  }

  function openPay(row: SheetRow) {
    const amount = defaultPayAmount(row.to_pay);
    setPayRow(row);
    setPayAmount(amount);
    setPayMethod("cash");
    setPayKind(amount ? "salary" : "advance");
    setPayNote("");
    setPayUuid(crypto.randomUUID());
    setPayError(null);
    setMsg(null);
  }

  async function onPay(e: FormEvent) {
    e.preventDefault();
    if (!payRow) return;
    const problem = payAmountProblem(payAmount, cur);
    if (problem) {
      setPayError(problem);
      return;
    }
    setPayBusy(true);
    setPayError(null);
    try {
      const res = await paySalary(
        client,
        buildPayBody({
          staffId: payRow.staff.id,
          month,
          amount: payAmount,
          method: payMethod,
          kind: payKind,
          note: payNote,
          clientUuid: payUuid,
        }),
      );
      const vp = res.voucher_print;
      const parts = [`Paid ${payMoney(res.expense.amount, cur)} to ${payRow.staff.name} · ${res.expense.number}.`];
      const pn = voucherPrintNote(vp);
      if (pn) parts.push(pn);
      if (res.expense.method === "cash" && !res.expense.till) parts.push("Not in Day close: no till is open.");
      setMsg({ text: parts.join(" "), tone: "ok" });
      const v =
        res.voucher ??
        voucherFromPayment({ expense: res.expense, shopName, staffName: payRow.staff.name, month, givenBy });
      const browser = shouldBrowserPrint(vp);
      setSlip(null);
      setVoucher({ voucher: v, printable: browser });
      if (browser) setPrintNonce((n) => n + 1);
      // The row comes back fresh; totals are re-read quietly.
      setSheet((s) => (s ? { ...s, rows: s.rows.map((r) => (r.staff.id === res.row.staff.id ? res.row : r)) } : s));
      setPayRow(null);
      void load(true);
    } catch (err) {
      setPayError(expenseErrorText(err, "Could not save the payment"));
    } finally {
      setPayBusy(false);
    }
  }

  function openAdj(row: SheetRow) {
    setAdjRow(row);
    setAdjKind("bonus");
    setAdjAmount("");
    setAdjNote("");
    setAdjError(null);
    setMsg(null);
  }

  async function onAdj(e: FormEvent) {
    e.preventDefault();
    if (!adjRow) return;
    const problem = payAmountProblem(adjAmount, cur) ?? adjustmentNoteProblem(adjNote);
    if (problem) {
      setAdjError(problem);
      return;
    }
    setAdjBusy(true);
    setAdjError(null);
    try {
      await addAdjustment(client, {
        staff_id: adjRow.staff.id,
        month,
        kind: adjKind,
        amount: amountForApi(adjAmount),
        note: adjNote.trim(),
      });
      setMsg({
        text: `${adjKind === "bonus" ? "Bonus" : "Cut"} of ${payMoney(amountForApi(adjAmount), cur)} added for ${adjRow.staff.name}.`,
        tone: "ok",
      });
      setAdjRow(null);
      await load(true);
    } catch (err) {
      setAdjError(expenseErrorText(err, "Could not add it"));
    } finally {
      setAdjBusy(false);
    }
  }

  async function doRemoveAdj() {
    if (!removeAdj) return;
    setRemoveBusy(true);
    try {
      await deleteAdjustment(client, removeAdj.adj.id);
      setMsg({ text: `Removed from ${removeAdj.row.staff.name}.`, tone: "ok" });
      setRemoveAdj(null);
      await load(true);
    } catch (err) {
      setMsg({ text: expenseErrorText(err, "Could not remove it"), tone: "error" });
      setRemoveAdj(null);
    } finally {
      setRemoveBusy(false);
    }
  }

  async function openSlip(row: SheetRow) {
    setSlipBusy(row.staff.id);
    setMsg(null);
    try {
      const data = await fetchPayslip(client, row.staff.id, month);
      setVoucher(null);
      setPaper(readStatementPaper());
      setSlip(data);
    } catch (err) {
      setMsg({ text: expenseErrorText(err, "Could not open the payslip"), tone: "error" });
    } finally {
      setSlipBusy(null);
    }
  }

  function pickPaper(next: StatementPaper) {
    setPaper(next);
    saveStatementPaper(next);
  }

  const needsAttendance = sheet?.rows.some((r) => r.needs_attendance) ?? false;
  const totalTo = sheet ? toPayLabel(sheet.totals.to_pay, cur) : null;

  return (
    <div className="exp pay">
      <section className="exp-card" aria-labelledby={`${formId}-h`}>
        <div className="exp-toolbar">
          <h2 id={`${formId}-h`} className="pay-title">
            Salary sheet{label ? ` · ${label}` : ""}
            {locked ? <span className="pay-lock-badge">Locked</span> : null}
          </h2>
          <div className="exp-toolbar-tools">
            <div className="exp-month-pick" role="group" aria-label="Month">
              <button
                type="button"
                className="exp-link"
                aria-label="Previous month"
                disabled={loading || !canStepMonth(month, thisMonth, -1)}
                onClick={() => go(-1)}
              >
                ‹
              </button>
              <output aria-live="polite" className="pay-month">
                {label || "…"}
              </output>
              <button
                type="button"
                className="exp-link"
                aria-label="Next month"
                disabled={loading || !canStepMonth(month, thisMonth, 1)}
                onClick={() => go(1)}
              >
                ›
              </button>
            </div>
            {sheet ? (
              locked ? (
                <button
                  type="button"
                  className="exp-link"
                  onClick={() => {
                    setLockError(null);
                    setLockAsk("unlock");
                  }}
                >
                  Unlock
                </button>
              ) : (
                <button
                  type="button"
                  className="exp-link"
                  disabled={!sheet.rows.length}
                  onClick={() => {
                    setLockError(null);
                    setLockAsk("lock");
                  }}
                >
                  Lock month
                </button>
              )
            ) : null}
            <AdminAction
              type="button"
              className="btn btn-ghost"
              disabled={!sheet || csvBusy}
              onClick={() => void downloadCsv()}
              icon="download"
              label={csvBusy ? "Downloading…" : "CSV"}
              showLabel
            />
          </div>
        </div>

        {locked && sheet ? (
          <p className="exp-hint" role="note">
            Locked{sheet.locked_at ? ` on ${formatDateTime(sheet.locked_at)}` : ""}
            {sheet.locked_by ? ` by ${sheet.locked_by}` : ""}. Earned, bonus and cut are fixed; paying the
            balance still works.
          </p>
        ) : null}
        {needsAttendance ? (
          <p className="exp-hint is-warn" role="note">
            Daily and hourly pay needs attendance (Shifts or the Attendance machine). Those rows show 0 earned
            until it is on.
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
        {loading && !sheet ? <p className="exp-hint">Loading the salary sheet…</p> : null}
        {sheet && sheet.rows.length === 0 ? (
          <p className="exp-hint">No staff yet. Add staff in Admin › Staff (with or without a login), then set their pay.</p>
        ) : null}

        {sheet && sheet.rows.length ? (
          <div className="exp-table-wrap">
            <table className="exp-table pay-table" aria-busy={loading}>
              <thead>
                <tr>
                  <th scope="col">Staff</th>
                  <th scope="col">Pay</th>
                  <th scope="col" className="num">
                    Days / Hours
                  </th>
                  <th scope="col" className="num">
                    Earned
                  </th>
                  <th scope="col" className="num">
                    Bonus / Cut
                  </th>
                  <th scope="col" className="num">
                    Paid
                  </th>
                  <th scope="col" className="num">
                    To pay
                  </th>
                  <th scope="col">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {sheet.rows.map((r) => {
                  const pl = payLabel(r.pay, cur);
                  const tp = toPayLabel(r.to_pay, cur);
                  return (
                    <tr key={r.staff.id}>
                      <td data-label="Staff" className="pay-cell-staff">
                        <StaffCell row={r} />
                      </td>
                      <td data-label="Pay">
                        {pl ? (
                          <>
                            {pl}
                            {r.rate_changed_in_month ? <span className="exp-staff-sub">rate changed this month</span> : null}
                          </>
                        ) : (
                          <button type="button" className="exp-link pay-setpay" onClick={() => onSetPay(r.staff.id)}>
                            Set pay
                          </button>
                        )}
                      </td>
                      <td data-label="Days / Hours" className="num">
                        {basisLabel(r)}
                        {r.needs_attendance ? <span className="exp-staff-sub pay-warn">Needs attendance</span> : null}
                      </td>
                      <td data-label="Earned" className="num">
                        {payMoney(r.earned, cur)}
                      </td>
                      <td data-label="Bonus / Cut" className="num">
                        {adjustmentLabel(r.bonus, r.deductions, cur)}
                        {r.adjustments.length ? (
                          <ul className="pay-adj-list" aria-label={`Bonus and cut for ${r.staff.name}`}>
                            {r.adjustments.map((a) => (
                              <li key={a.id}>
                                <span>
                                  {a.kind === "bonus" ? "+" : "−"}
                                  {payMoney(a.amount, cur)} {a.note}
                                </span>
                                {!locked ? (
                                  <button
                                    type="button"
                                    className="pay-x"
                                    aria-label={`Remove ${a.kind === "bonus" ? "bonus" : "cut"} ${a.note}`}
                                    onClick={() => setRemoveAdj({ row: r, adj: a })}
                                  >
                                    ✕
                                  </button>
                                ) : null}
                              </li>
                            ))}
                          </ul>
                        ) : null}
                      </td>
                      <td data-label="Paid" className="num">
                        {payMoney(r.paid, cur)}
                        {r.payments.length ? (
                          <span className="exp-staff-sub">
                            {r.payments.length} payment{r.payments.length === 1 ? "" : "s"}
                          </span>
                        ) : null}
                      </td>
                      <td data-label="To pay" className={`num pay-topay is-${tp.tone}`}>
                        {tp.text}
                      </td>
                      <td className="pay-actions">
                        <button type="button" className="exp-link pay-primary" onClick={() => openPay(r)}>
                          Pay
                        </button>
                        {!locked ? (
                          <button type="button" className="exp-link" onClick={() => openAdj(r)}>
                            + Bonus / cut
                          </button>
                        ) : null}
                        <button
                          type="button"
                          className="exp-link"
                          disabled={slipBusy === r.staff.id}
                          onClick={() => void openSlip(r)}
                        >
                          {slipBusy === r.staff.id ? "Opening…" : "Payslip"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
              <tfoot>
                <tr>
                  <td className="pay-cell-staff">Total</td>
                  <td className="pay-empty-cell" />
                  <td className="pay-empty-cell" />
                  <td data-label="Earned" className="num">
                    {payMoney(sheet.totals.earned, cur)}
                  </td>
                  <td data-label="Bonus / Cut" className="num">
                    {adjustmentLabel(sheet.totals.bonus, sheet.totals.deductions, cur)}
                  </td>
                  <td data-label="Paid" className="num">
                    {payMoney(sheet.totals.paid, cur)}
                  </td>
                  <td data-label="To pay" className={`num pay-topay is-${totalTo?.tone ?? "clear"}`}>
                    {totalTo?.text}
                  </td>
                  <td className="pay-empty-cell" />
                </tr>
              </tfoot>
            </table>
          </div>
        ) : null}

        {msg ? (
          <p className={`exp-msg is-${msg.tone}`} role={msg.tone === "error" ? "alert" : "status"}>
            {msg.text}
          </p>
        ) : null}
        <p className="exp-note">
          Monthly pay needs no attendance; daily and hourly pay count the days and hours from Attendance. Every
          payment here is a Salary entry in the Expenses book with its voucher, and cash comes off Day close.
        </p>
      </section>

      {voucher ? (
        <section className="exp-card pay-voucher" aria-label="Salary voucher">
          <h3>Salary voucher (80 mm printer)</h3>
          <VoucherSlip voucher={voucher.voucher} printable={voucher.printable} />
          <div className="exp-slip-actions">
            {voucher.printable ? (
              <button type="button" className="exp-link" onClick={() => window.print()}>
                Print again
              </button>
            ) : null}
            <button type="button" className="exp-link" onClick={() => setVoucher(null)}>
              Close
            </button>
          </div>
        </section>
      ) : null}

      {slip ? (
        <section className="exp-card" aria-label="Payslip preview">
          <div className="ss-preview-actions" style={{ justifyContent: "space-between", marginBottom: "0.75rem" }}>
            <h3 style={{ margin: 0 }}>Payslip · {slip.staff.name}</h3>
            <div className="ss-preview-actions">
              <AdminAction
                type="button"
                className="btn btn-primary"
                onClick={() => window.print()}
                icon="print"
                label="Print now"
                showLabel
              />
              <AdminAction
                type="button"
                className="btn btn-ghost"
                onClick={() => setSlip(null)}
                icon="close"
                label="Close"
                showLabel
              />
            </div>
          </div>
          <div className="ss-preview-actions" role="group" aria-label="Paper" style={{ marginBottom: "0.5rem" }}>
            <button
              type="button"
              className={paper === "80mm" ? "btn btn-primary ss-paper-btn" : "btn btn-ghost ss-paper-btn"}
              aria-pressed={paper === "80mm"}
              onClick={() => pickPaper("80mm")}
            >
              80 mm bill printer
            </button>
            <button
              type="button"
              className={paper === "a4" ? "btn btn-primary ss-paper-btn" : "btn btn-ghost ss-paper-btn"}
              aria-pressed={paper === "a4"}
              onClick={() => pickPaper("a4")}
            >
              A4 paper
            </button>
          </div>
          <PayslipSheet slip={slip} paper={paper} />
        </section>
      ) : null}

      <AdminDrawer
        open={!!payRow}
        title={payRow ? `Pay · ${payRow.staff.name} · ${label}` : "Pay"}
        onClose={() => !payBusy && setPayRow(null)}
      >
        {payRow ? (
          <form onSubmit={onPay} noValidate className="exp pay-form">
            <p className="exp-hint" style={{ marginTop: 0 }}>
              To pay: <b>{toPayLabel(payRow.to_pay, cur).text}</b> · Earned {payMoney(payRow.earned, cur)} · Paid{" "}
              {payMoney(payRow.paid, cur)}
            </p>
            <label className="exp-label" htmlFor={`${formId}-amount`}>
              Amount
            </label>
            <input
              id={`${formId}-amount`}
              className="exp-input is-amount"
              inputMode="decimal"
              autoComplete="off"
              value={payAmount}
              aria-invalid={!!payError}
              onChange={(e) => {
                setPayAmount(cleanAmountInput(e.target.value));
                setPayError(null);
              }}
            />
            <div className="pay-segs">
              <div className="exp-seg" role="group" aria-label="Paid by">
                {(["cash", "upi"] as const).map((m) => (
                  <button key={m} type="button" aria-pressed={payMethod === m} onClick={() => setPayMethod(m)}>
                    {m === "cash" ? "Cash" : "UPI"}
                  </button>
                ))}
              </div>
              <div className="exp-seg" role="group" aria-label="Kind of payment">
                {(["advance", "salary"] as const).map((k) => (
                  <button key={k} type="button" aria-pressed={payKind === k} onClick={() => setPayKind(k)}>
                    {k === "advance" ? "Advance" : "Salary"}
                  </button>
                ))}
              </div>
            </div>
            <label className="exp-label" htmlFor={`${formId}-note`}>
              Note (optional)
            </label>
            <input
              id={`${formId}-note`}
              className="exp-input"
              value={payNote}
              maxLength={PAY_NOTE_MAX}
              autoComplete="off"
              onChange={(e) => setPayNote(e.target.value)}
            />
            {payError ? (
              <p className="exp-msg is-error" role="alert">
                {payError}
              </p>
            ) : null}
            <button type="submit" className="exp-save" disabled={payBusy}>
              {payBusy ? "Saving…" : "Save & print voucher"}
            </button>
            <p className="exp-note">
              Saved as a Salary entry for {label} in the Expenses book.
              {payKind === "advance" ? " Marked “Advance”." : ""}
            </p>
          </form>
        ) : null}
      </AdminDrawer>

      <AdminDrawer
        open={!!adjRow}
        title={adjRow ? `Bonus / cut · ${adjRow.staff.name} · ${label}` : "Bonus / cut"}
        onClose={() => !adjBusy && setAdjRow(null)}
      >
        {adjRow ? (
          <form onSubmit={onAdj} noValidate className="exp pay-form">
            <div className="exp-seg" role="group" aria-label="Bonus or cut">
              {(["bonus", "deduction"] as const).map((k) => (
                <button key={k} type="button" aria-pressed={adjKind === k} onClick={() => setAdjKind(k)}>
                  {k === "bonus" ? "Bonus" : "Cut"}
                </button>
              ))}
            </div>
            <label className="exp-label" htmlFor={`${formId}-adj-amount`}>
              Amount
            </label>
            <input
              id={`${formId}-adj-amount`}
              className="exp-input is-amount"
              inputMode="decimal"
              autoComplete="off"
              value={adjAmount}
              onChange={(e) => {
                setAdjAmount(cleanAmountInput(e.target.value));
                setAdjError(null);
              }}
            />
            <label className="exp-label" htmlFor={`${formId}-adj-note`}>
              Reason
            </label>
            <input
              id={`${formId}-adj-note`}
              className="exp-input"
              value={adjNote}
              maxLength={ADJ_NOTE_MAX}
              placeholder={adjKind === "bonus" ? "e.g. Onam bonus" : "e.g. Broken glass"}
              autoComplete="off"
              onChange={(e) => {
                setAdjNote(e.target.value);
                setAdjError(null);
              }}
            />
            {adjError ? (
              <p className="exp-msg is-error" role="alert">
                {adjError}
              </p>
            ) : null}
            <button type="submit" className="exp-save" disabled={adjBusy}>
              {adjBusy ? "Saving…" : adjKind === "bonus" ? "Add bonus" : "Add cut"}
            </button>
          </form>
        ) : null}
      </AdminDrawer>

      {lockAsk === "lock" ? (
        <ConfirmSheet
          title={`Lock ${label}?`}
          confirmLabel="Lock month"
          busy={lockBusy}
          onConfirm={() => void doLock()}
          onCancel={() => setLockAsk(null)}
        >
          <p style={{ margin: 0 }}>
            Earned, bonus and cut are fixed as they are now; later attendance changes do not move them. You can still
            pay the balance, and unlock with a reason.
          </p>
          {lockError ? (
            <p role="alert" className="pay-sheet-error">
              {lockError}
            </p>
          ) : null}
        </ConfirmSheet>
      ) : null}
      {lockAsk === "unlock" ? (
        <PromptSheet
          title={`Unlock ${label}?`}
          label="Reason (required)"
          placeholder="e.g. Attendance was fixed"
          maxLength={UNLOCK_REASON_MAX}
          confirmLabel="Unlock"
          busy={lockBusy}
          validate={unlockReasonProblem}
          onConfirm={(v) => void doUnlock(v)}
          onCancel={() => setLockAsk(null)}
        >
          <p style={{ margin: 0 }}>The sheet is worked out again from today&apos;s pay and attendance.</p>
          {lockError ? (
            <p role="alert" className="pay-sheet-error">
              {lockError}
            </p>
          ) : null}
        </PromptSheet>
      ) : null}
      {removeAdj ? (
        <ConfirmSheet
          title={`Remove this ${removeAdj.adj.kind === "bonus" ? "bonus" : "cut"}?`}
          confirmLabel="Remove"
          cancelLabel="Keep"
          danger
          busy={removeBusy}
          onConfirm={() => void doRemoveAdj()}
          onCancel={() => setRemoveAdj(null)}
        >
          <p style={{ margin: 0 }}>
            {removeAdj.row.staff.name}: {removeAdj.adj.kind === "bonus" ? "+" : "−"}
            {payMoney(removeAdj.adj.amount, cur)} {removeAdj.adj.note}
          </p>
        </ConfirmSheet>
      ) : null}
    </div>
  );
}
