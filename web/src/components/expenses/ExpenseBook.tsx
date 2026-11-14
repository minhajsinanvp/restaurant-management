"use client";

import "@/styles/expenses.css";

import { useCallback, useEffect, useId, useMemo, useState, type FormEvent, type ReactNode } from "react";

import { PromptSheet } from "@/components/pos/PromptSheet";
import { VoucherSlip } from "@/components/expenses/VoucherSlip";
import { ApiError } from "@/lib/apiCore";
import { formatDateTime, formatTime } from "@/lib/datetime";
import {
  addExpenseType,
  amountProblem,
  buildExpenseBody,
  cancelExpense,
  cancelReasonProblem,
  cleanAmountInput,
  draftVoucher,
  expenseMeta,
  expenseTitle,
  fetchExpenses,
  fetchExpenseTypes,
  fetchPaidTo,
  fetchSalarySheet,
  monthLabel,
  monthOf,
  NOTE_MAX,
  PAID_TO_MAX,
  pickableTypes,
  reprintVoucher,
  salaryMonthChoices,
  setExpenseTypeActive,
  shouldBrowserPrint,
  voucherPrintNote,
  type CreatedExpense,
  type Expense,
  type ExpenseApi,
  type ExpenseBody,
  type ExpenseMethod,
  type ExpenseSettings,
  type ExpenseTotals,
  type ExpenseType,
  type PaidToSuggestion,
  type SalaryRow,
  type Voucher,
} from "@/lib/expenses";
import { formatCurrency } from "@/lib/money";
import { useOnline } from "@/lib/ui/useOnline";

/** What a save gave back: the saved entry, or (POS, offline) a job left in the outbox. */
export type CreateOutcome = { kind: "saved"; data: CreatedExpense } | { kind: "queued" };

/** First field message of a 400 (`details.amount` …), else the error's own message (with Ref). */
export function expenseErrorText(err: unknown, fallback: string): string {
  if (!(err instanceof ApiError)) return fallback;
  const d = err.details;
  if (err.status === 400 && d && typeof d === "object" && !Array.isArray(d)) {
    for (const v of Object.values(d as Record<string, unknown>)) {
      const first = Array.isArray(v) ? v[0] : v;
      if (typeof first === "string" && first) {
        return err.requestId ? `${first} (Ref: ${err.requestId})` : first;
      }
    }
  }
  return err.message || fallback;
}

type Shown = { voucher: Voucher; printable: boolean; note: string | null };

/**
 * The book itself (expenses.md § Web): New expense form (type chips with the Malayalam name,
 * amount, Cash / UPI, Paid to with earlier names, note, staff for Salary, Save & print voucher),
 * today's list (cancelled rows struck through with "Cancelled: reason", Cancel with a reason,
 * Print), and the voucher slip, which follows the form and prints in the browser when the
 * server says no print app can. Shared by Admin › Expenses (Book) and POS › Expenses.
 */
export function ExpenseBook({
  client,
  settings,
  create,
  shopName,
  givenBy,
  ownOnly = false,
  aside,
  onChanged,
}: {
  client: ExpenseApi;
  settings: ExpenseSettings;
  /** POST the entry (Admin: online; POS: through the offline outbox). */
  create: (body: ExpenseBody, clientUuid: string) => Promise<CreateOutcome>;
  shopName: string;
  /** The signed-in name, for the slip preview's "Given by". */
  givenBy: string;
  /** POS: today's list shows only the signed-in user's entries. */
  ownOnly?: boolean;
  /** More cards under the slip (Admin: this month by type). */
  aside?: ReactNode;
  /** An entry was saved or cancelled (Admin refreshes the month card). */
  onChanged?: () => void;
}) {
  const perms = settings.permissions;
  const currency = settings.currency_code || "INR";
  const today = settings.today;
  const online = useOnline();
  const formId = useId();

  const [types, setTypes] = useState<ExpenseType[]>([]);
  const [typesError, setTypesError] = useState<string | null>(null);
  const [typeId, setTypeId] = useState("");
  const [amount, setAmount] = useState("");
  const [method, setMethod] = useState<ExpenseMethod>("cash");
  const [paidTo, setPaidTo] = useState("");
  const [note, setNote] = useState("");
  const [staffId, setStaffId] = useState("");
  const [salaryMonth, setSalaryMonth] = useState(monthOf(today));
  const [touched, setTouched] = useState(false);
  const [suggestions, setSuggestions] = useState<PaidToSuggestion[]>([]);
  const [staff, setStaff] = useState<SalaryRow[]>([]);

  const [rows, setRows] = useState<Expense[]>([]);
  const [totals, setTotals] = useState<ExpenseTotals | null>(null);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState<string | null>(null);

  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ text: string; tone: "ok" | "error" } | null>(null);
  const [shown, setShown] = useState<Shown | null>(null);
  const [printNonce, setPrintNonce] = useState(0);
  const [rowBusy, setRowBusy] = useState<string | null>(null);
  const [cancelTarget, setCancelTarget] = useState<Expense | null>(null);
  const [cancelBusy, setCancelBusy] = useState(false);
  const [cancelError, setCancelError] = useState<string | null>(null);
  const [typesOpen, setTypesOpen] = useState(false);

  const pickable = useMemo(() => pickableTypes(types, perms), [types, perms]);
  const type = pickable.find((t) => t.id === typeId) ?? null;
  const isSalary = !!type?.is_salary;

  const loadTypes = useCallback(async () => {
    try {
      const list = await fetchExpenseTypes(client, perms.manage);
      setTypes(list);
      setTypesError(null);
      setTypeId((prev) => {
        const ok = pickableTypes(list, perms);
        return ok.some((t) => t.id === prev) ? prev : ok[0]?.id || "";
      });
    } catch (err) {
      setTypesError(expenseErrorText(err, "Could not load the expense types"));
    }
  }, [client, perms]);

  const loadList = useCallback(async () => {
    try {
      const query: Record<string, string> = { from: today, to: today };
      if (ownOnly) query.mine = "1";
      const res = await fetchExpenses(client, query);
      setRows(res.rows);
      setTotals(res.totals);
      setListError(null);
    } catch (err) {
      setListError(expenseErrorText(err, "Could not load today's expenses"));
    } finally {
      setListLoading(false);
    }
  }, [client, ownOnly, today]);

  useEffect(() => {
    void loadTypes();
    void loadList();
  }, [loadTypes, loadList]);

  useEffect(() => {
    if (!perms.salary) return;
    let live = true;
    fetchSalarySheet(client)
      .then((sheet) => {
        if (!live) return;
        setStaff(sheet.rows.filter((r) => r.staff.is_active));
      })
      .catch(() => {
        if (live) setStaff([]);
      });
    return () => {
      live = false;
    };
  }, [client, perms.salary]);

  useEffect(() => {
    if (!typeId) return;
    let live = true;
    fetchPaidTo(client, typeId)
      .then((list) => {
        if (live) setSuggestions(list);
      })
      .catch(() => {
        if (live) setSuggestions([]);
      });
    return () => {
      live = false;
    };
  }, [client, typeId]);

  // Browser print once the printable slip is on screen.
  useEffect(() => {
    if (!printNonce) return;
    const t = window.setTimeout(() => window.print(), 60);
    return () => window.clearTimeout(t);
  }, [printNonce]);

  function edited() {
    setTouched(true);
    if (shown) setShown(null);
  }

  const problem = amountProblem(amount, settings.max_amount, currency);
  const staffProblem = isSalary && !staffId ? "Pick the staff member for a salary voucher." : null;

  async function onSave(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (!type) {
      setMessage({ text: "Pick a type first.", tone: "error" });
      return;
    }
    if (problem || staffProblem) {
      setMessage({ text: (problem || staffProblem) as string, tone: "error" });
      return;
    }
    const body = buildExpenseBody({ type, amount, method, paidTo, note, staffId, salaryMonth });
    const uuid = crypto.randomUUID();
    setBusy(true);
    setMessage(null);
    try {
      const out = await create(body, uuid);
      if (out.kind === "queued") {
        setMessage({
          text: `No internet: ${formatCurrency(body.amount, currency)} for ${type.name} is kept on this device and is saved when the internet is back. Print its voucher from the list then.`,
          tone: "ok",
        });
      } else {
        const { expense, voucher_print: vp, voucher } = out.data;
        const parts = [`Saved ${expense.number}.`];
        const pn = voucherPrintNote(vp);
        if (pn) parts.push(pn);
        if (expense.method === "cash" && !expense.till && settings.day_close.on) {
          parts.push("Not in Day close: no till is open.");
        }
        setMessage({ text: parts.join(" "), tone: "ok" });
        const browser = shouldBrowserPrint(vp);
        setShown({ voucher, printable: browser, note: null });
        if (browser) setPrintNonce((n) => n + 1);
      }
      setAmount("");
      setNote("");
      setPaidTo("");
      setTouched(false);
      onChanged?.();
      await loadList();
      if (isSalary && perms.salary) {
        fetchSalarySheet(client)
          .then((sheet) => setStaff(sheet.rows.filter((r) => r.staff.is_active)))
          .catch(() => {});
      }
    } catch (err) {
      setMessage({ text: expenseErrorText(err, "Could not save the expense"), tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  async function onPrint(row: Expense) {
    setRowBusy(row.id);
    setMessage(null);
    try {
      const res = await reprintVoucher(client, row.id);
      const browser = shouldBrowserPrint(res.voucher_print);
      setShown({ voucher: res.voucher, printable: browser, note: voucherPrintNote(res.voucher_print) });
      if (browser) setPrintNonce((n) => n + 1);
      else setMessage({ text: `${row.number}: ${voucherPrintNote(res.voucher_print) ?? "Voucher sent."}`, tone: "ok" });
    } catch (err) {
      setMessage({ text: expenseErrorText(err, "Could not print the voucher"), tone: "error" });
    } finally {
      setRowBusy(null);
    }
  }

  async function onCancelConfirm(reason: string) {
    if (!cancelTarget) return;
    setCancelBusy(true);
    setCancelError(null);
    try {
      const updated = await cancelExpense(client, cancelTarget.id, reason);
      setRows((list) => list.map((r) => (r.id === updated.id ? updated : r)));
      setMessage({
        text: `Cancelled ${updated.number}.${updated.method === "cash" && updated.till?.status === "open" ? " The cash is back in Day close." : ""}`,
        tone: "ok",
      });
      setCancelTarget(null);
      onChanged?.();
      await loadList();
    } catch (err) {
      setCancelError(expenseErrorText(err, "Could not cancel the entry"));
    } finally {
      setCancelBusy(false);
    }
  }

  const staffName = staff.find((s) => s.staff.id === staffId)?.staff.name ?? "";
  const draft = draftVoucher({
    shopName,
    address: shown?.voucher.address ?? "",
    type,
    staffName,
    salaryMonth,
    paidTo,
    note,
    method,
    amount,
    currency,
    givenBy,
    dateText: formatDateTime(new Date().toISOString()),
  });
  const slip = shown?.voucher ?? draft;
  const listId = `${formId}-paidto`;
  const amountId = `${formId}-amount`;
  const paidToId = `${formId}-paidto-input`;
  const noteId = `${formId}-note`;
  const staffSelId = `${formId}-staff`;
  const monthSelId = `${formId}-month`;

  return (
    <div className="exp">
      <div className="exp-grid">
        <section className="exp-card" aria-labelledby={`${formId}-h`}>
          <h2 id={`${formId}-h`}>New expense</h2>
          {!online ? (
            <div className="exp-offline" role="status">
              You’re offline.{" "}
              {ownOnly
                ? "An expense saved now is kept on this device and sent when the internet is back."
                : "Connect to the internet to save expenses."}
            </div>
          ) : null}
          <form onSubmit={onSave} noValidate>
            <span className="exp-label" id={`${formId}-types`}>
              Type
            </span>
            {typesError ? (
              <div className="exp-msg is-error" role="alert">
                {typesError}{" "}
                <button type="button" className="exp-link" onClick={() => void loadTypes()}>
                  Try again
                </button>
              </div>
            ) : null}
            <div className="exp-chips" role="group" aria-labelledby={`${formId}-types`}>
              {!types.length && !typesError ? <span className="exp-hint">Loading types…</span> : null}
              {pickable.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  className="exp-chip"
                  aria-pressed={t.id === typeId}
                  onClick={() => {
                    setTypeId(t.id);
                    edited();
                  }}
                >
                  {t.name_ml ? (
                    <>
                      <span lang="ml">{t.name_ml}</span>
                      <small className="exp-chip-en">{t.name}</small>
                    </>
                  ) : (
                    <span className="exp-chip-en">{t.name}</span>
                  )}
                </button>
              ))}
              {perms.manage ? (
                <button
                  type="button"
                  className="exp-chip is-add"
                  aria-expanded={typesOpen}
                  onClick={() => setTypesOpen((v) => !v)}
                >
                  <span className="exp-chip-en">+ Add type</span>
                  <small lang="ml">നിങ്ങളുടേത്</small>
                </button>
              ) : null}
            </div>
            {typesOpen && perms.manage ? (
              <TypeManager
                client={client}
                types={types}
                salary={perms.salary}
                onChanged={() => void loadTypes()}
                onClose={() => setTypesOpen(false)}
              />
            ) : null}

            {isSalary ? (
              <div className="exp-row">
                <div className="exp-grow">
                  <label className="exp-label" htmlFor={staffSelId}>
                    Staff name
                  </label>
                  <select
                    id={staffSelId}
                    className="exp-input"
                    value={staffId}
                    aria-invalid={touched && !!staffProblem}
                    onChange={(e) => {
                      setStaffId(e.target.value);
                      edited();
                    }}
                  >
                    <option value="">Pick staff…</option>
                    {staff.map((s) => (
                      <option key={s.staff.id} value={s.staff.id}>
                        {s.staff.name}
                        {s.balance != null ? ` · balance ${formatCurrency(s.balance, currency)}` : ""}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="exp-grow">
                  <label className="exp-label" htmlFor={monthSelId}>
                    For month
                  </label>
                  <select
                    id={monthSelId}
                    className="exp-input"
                    value={salaryMonth}
                    onChange={(e) => {
                      setSalaryMonth(e.target.value);
                      edited();
                    }}
                  >
                    {salaryMonthChoices(monthOf(today)).map((m) => (
                      <option key={m} value={m}>
                        {monthLabel(m)}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            ) : null}

            <label className="exp-label" htmlFor={amountId}>
              Amount
            </label>
            <div className="exp-row">
              <div className="exp-grow">
                <input
                  id={amountId}
                  className="exp-input is-amount"
                  inputMode="decimal"
                  autoComplete="off"
                  placeholder="0"
                  value={amount}
                  aria-invalid={touched && !!problem}
                  onChange={(e) => {
                    setAmount(cleanAmountInput(e.target.value));
                    edited();
                  }}
                />
              </div>
              <div className="exp-seg" role="group" aria-label="Paid by">
                {(["cash", "upi"] as const)
                  .filter((m) => !settings.methods?.length || settings.methods.includes(m))
                  .map((m) => (
                    <button
                      key={m}
                      type="button"
                      aria-pressed={method === m}
                      onClick={() => {
                        setMethod(m);
                        edited();
                      }}
                    >
                      {m === "cash" ? "Cash" : "UPI"}
                    </button>
                  ))}
              </div>
            </div>

            <label className="exp-label" htmlFor={paidToId}>
              Paid to (optional)
            </label>
            <input
              id={paidToId}
              className="exp-input"
              list={listId}
              maxLength={PAID_TO_MAX}
              autoComplete="off"
              placeholder="e.g. Rahim Chicken Centre"
              value={paidTo}
              onChange={(e) => {
                setPaidTo(e.target.value);
                edited();
              }}
            />
            <datalist id={listId}>
              {suggestions.map((s) => (
                <option key={s.name} value={s.name} />
              ))}
            </datalist>

            <label className="exp-label" htmlFor={noteId}>
              Note (optional)
            </label>
            <input
              id={noteId}
              className="exp-input"
              maxLength={NOTE_MAX}
              autoComplete="off"
              placeholder="e.g. 2 cylinders"
              value={note}
              onChange={(e) => {
                setNote(e.target.value);
                edited();
              }}
            />

            <button
              type="submit"
              className="exp-save"
              disabled={busy || !type || (!online && !ownOnly)}
            >
              {busy ? "Saving…" : settings.voucher_print ? "Save & print voucher" : "Save expense"}
            </button>
            {method === "cash" && settings.day_close.on && !settings.day_close.till_open ? (
              <p className="exp-hint is-warn">No till is open: a cash expense saved now is not in Day close.</p>
            ) : null}
            <div className={`exp-msg${message ? ` is-${message.tone}` : ""}`} role={message?.tone === "error" ? "alert" : "status"}>
              {message?.text ?? ""}
            </div>
          </form>

          <div className="exp-list" aria-live="polite">
            <div className="exp-list-head">
              <span className="exp-label">{ownOnly ? "Today · your entries" : "Today"}</span>
              {totals ? (
                <span className="exp-hint" style={{ margin: 0 }}>
                  {totals.count} {totals.count === 1 ? "entry" : "entries"} · {formatCurrency(totals.total, currency)}
                </span>
              ) : null}
            </div>
            {listLoading ? <p className="exp-hint">Loading today’s expenses…</p> : null}
            {listError ? (
              <div className="exp-msg is-error" role="alert">
                {listError}{" "}
                <button type="button" className="exp-link" onClick={() => void loadList()}>
                  Try again
                </button>
              </div>
            ) : null}
            {!listLoading && !listError && rows.length === 0 ? (
              <p className="exp-hint">Nothing paid out today yet. Saved expenses show here.</p>
            ) : null}
            {rows.map((r) => {
              const cancelled = r.status === "cancelled";
              return (
                <div key={r.id} className={`exp-item${cancelled ? " is-cancelled" : ""}`}>
                  <span className="exp-item-title">
                    {expenseTitle(r)}
                    {r.type.name_ml ? (
                      <span className="exp-ml" lang="ml">
                        {r.type.name_ml}
                      </span>
                    ) : null}
                  </span>
                  <span className="exp-amt">{formatCurrency(r.amount, r.currency_code || currency)}</span>
                  <span className="exp-item-meta">
                    {expenseMeta(r, formatTime(r.created_at))}
                    {r.method === "cash" && !r.till && !cancelled && settings.day_close.on ? " · not in Day close" : ""}
                    {cancelled ? (
                      <>
                        {" · "}
                        <b className="exp-cancelled-note">Cancelled: {r.cancel_reason}</b>
                      </>
                    ) : null}
                  </span>
                  <span className="exp-item-actions">
                    <button
                      type="button"
                      className="exp-link"
                      disabled={rowBusy === r.id}
                      onClick={() => void onPrint(r)}
                      aria-label={`Print voucher ${r.number}`}
                    >
                      {rowBusy === r.id ? "Printing…" : "Print"}
                    </button>
                    {!cancelled && r.can_cancel ? (
                      <button
                        type="button"
                        className="exp-link is-danger"
                        onClick={() => {
                          setCancelError(null);
                          setCancelTarget(r);
                        }}
                        aria-label={`Cancel ${r.number}`}
                      >
                        Cancel…
                      </button>
                    ) : null}
                  </span>
                </div>
              );
            })}
          </div>
        </section>

        <div className="exp-side">
          <section className="exp-card" aria-label="Voucher slip">
            <h3>
              Voucher slip (80 mm printer){" "}
              {!shown ? <span className="exp-note-inline">· preview</span> : null}
            </h3>
            <VoucherSlip voucher={slip} printable={!!shown?.printable} />
            {shown ? (
              <div className="exp-slip-actions">
                {shown.printable ? (
                  <button type="button" className="exp-link" onClick={() => window.print()}>
                    Print again
                  </button>
                ) : null}
                <button type="button" className="exp-link" onClick={() => setShown(null)}>
                  Close
                </button>
              </div>
            ) : null}
            {shown?.note ? <p className="exp-note">{shown.note}</p> : null}
            {!settings.voucher_print ? (
              <p className="exp-note">
                Voucher printing is off for this shop: tap Print on an entry to print its voucher.
              </p>
            ) : null}
          </section>
          {aside}
          <section className="exp-card">
            <h3>Rules</h3>
            <ul className="exp-note" style={{ margin: 0, paddingLeft: 18 }}>
              <li>{perms.salary ? "Cashier and owner write expenses; salary only the owner." : "Write every amount paid out from the shop here."}</li>
              <li>
                A wrong entry is never deleted: <b>Cancel with a reason</b>. It stays struck through and the cash goes
                back in Day close.
              </li>
              <li>Cash expenses lower the expected cash in Day close by themselves. UPI does not touch the drawer.</li>
            </ul>
          </section>
        </div>
      </div>

      {cancelTarget ? (
        <PromptSheet
          title={`Cancel ${cancelTarget.number}?`}
          label="Reason (required)"
          placeholder="e.g. Entered twice"
          maxLength={200}
          confirmLabel="Cancel entry"
          cancelLabel="Keep it"
          danger
          busy={cancelBusy}
          validate={cancelReasonProblem}
          onConfirm={(v) => void onCancelConfirm(v)}
          onCancel={() => setCancelTarget(null)}
        >
          <p style={{ margin: 0 }}>
            {expenseTitle(cancelTarget)} · {formatCurrency(cancelTarget.amount, cancelTarget.currency_code || currency)}.
            It stays in the book struck through{cancelTarget.method === "cash" ? " and the cash goes back in Day close" : ""}.
          </p>
          {cancelError ? (
            <p role="alert" style={{ color: "#b42318", margin: "0.5rem 0 0" }}>
              {cancelError}
            </p>
          ) : null}
        </PromptSheet>
      ) : null}
    </div>
  );
}

/** Owner / manager: add a shop type (name + Malayalam), hide or show one. */
function TypeManager({
  client,
  types,
  salary,
  onChanged,
  onClose,
}: {
  client: ExpenseApi;
  types: ExpenseType[];
  salary: boolean;
  onChanged: () => void;
  onClose: () => void;
}) {
  const id = useId();
  const [name, setName] = useState("");
  const [nameMl, setNameMl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const list = types.filter((t) => !t.is_salary || salary);

  async function add() {
    if (!name.trim()) {
      setError("Write the type name.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await addExpenseType(client, name, nameMl);
      setName("");
      setNameMl("");
      onChanged();
    } catch (err) {
      setError(expenseErrorText(err, "Could not add the type"));
    } finally {
      setBusy(false);
    }
  }

  async function toggle(t: ExpenseType) {
    setBusy(true);
    setError(null);
    try {
      await setExpenseTypeActive(client, t.id, !t.is_active);
      onChanged();
    } catch (err) {
      setError(expenseErrorText(err, "Could not change the type"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="exp-card" style={{ marginTop: 10 }}>
      <div className="exp-row">
        <div className="exp-grow">
          <label className="exp-label" htmlFor={`${id}-n`}>
            New type (English)
          </label>
          <input
            id={`${id}-n`}
            className="exp-input"
            maxLength={40}
            placeholder="e.g. Pepsi crates"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div className="exp-grow">
          <label className="exp-label" htmlFor={`${id}-m`}>
            Malayalam name (optional)
          </label>
          <input
            id={`${id}-m`}
            className="exp-input"
            lang="ml"
            maxLength={40}
            value={nameMl}
            onChange={(e) => setNameMl(e.target.value)}
          />
        </div>
      </div>
      <div className="exp-row" style={{ marginTop: 8 }}>
        <button type="button" className="exp-link" disabled={busy} onClick={() => void add()}>
          Add type
        </button>
        <button type="button" className="exp-link" onClick={onClose}>
          Done
        </button>
      </div>
      {error ? (
        <div className="exp-msg is-error" role="alert">
          {error}
        </div>
      ) : null}
      <span className="exp-label">Your types</span>
      <ul className="exp-type-list">
        {list.map((t) => (
          <li key={t.id}>
            <span className={t.is_active ? undefined : "is-hidden"}>
              {t.name}
              {t.name_ml ? (
                <span lang="ml" style={{ marginLeft: 6, fontFamily: "var(--exp-ml)" }}>
                  {t.name_ml}
                </span>
              ) : null}
            </span>
            <button type="button" className="exp-link" disabled={busy} onClick={() => void toggle(t)}>
              {t.is_active ? "Hide" : "Show"}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
