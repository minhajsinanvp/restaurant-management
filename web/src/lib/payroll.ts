/**
 * Payroll (docs/v2/types/payroll.md): API shapes, the calls Admin › Payroll makes, and the pure
 * helpers the screens draw with. Owner only, module `hr.payroll`. Money stays a decimal string
 * from the API and is shown with the shop's `currency_code` (never a symbol).
 */

import {
  amountForApi,
  amountProblem,
  monthLabel,
  shiftMonth,
  type Expense,
  type ExpenseMethod,
  type Voucher,
  type VoucherPrint,
} from "@/lib/expenses";
import { ApiError } from "@/lib/apiCore";
import { formatMenuMoney, moneyUnits } from "@/lib/money";

// ---- Shapes (payroll.md § API) --------------------------------------------------------------

export type PayType = "monthly" | "daily" | "hourly";

export type PayrollStaff = {
  id: string;
  name: string;
  job_title: string;
  can_sign_in: boolean;
  role: string;
  is_active: boolean;
};

export type PayRateRow = {
  id: string;
  pay_type: PayType;
  amount: string;
  effective_from: string;
  created_at: string;
  created_by: string;
};

export type PayStaffRow = {
  staff: PayrollStaff;
  current: PayRateRow | null;
  legacy_monthly: string | null;
  history: PayRateRow[];
};

export type PayStaffList = { currency_code: string; today: string; rows: PayStaffRow[] };

export type SheetPay = { pay_type: PayType; amount: string; effective_from: string };

export type SheetBasis = { days: string; half_days: string; hours: string };

export type PayAdjustment = {
  id: string;
  kind: "bonus" | "deduction";
  amount: string;
  note: string;
  created_at: string;
};

export type PayPayment = {
  id: string;
  number: string;
  date: string;
  amount: string;
  method: string;
  note: string;
  is_advance: boolean;
};

export type SheetRow = {
  staff: PayrollStaff;
  pay: SheetPay | null;
  rate_changed_in_month: boolean;
  basis: SheetBasis;
  needs_attendance: boolean;
  earned: string;
  bonus: string;
  deductions: string;
  paid: string;
  to_pay: string;
  adjustments: PayAdjustment[];
  payments: PayPayment[];
};

export type SheetTotals = { earned: string; bonus: string; deductions: string; paid: string; to_pay: string };

export type PayrollSheet = {
  month: string;
  month_label: string;
  currency_code: string;
  locked: boolean;
  locked_at: string | null;
  locked_by: string | null;
  attendance_on: boolean;
  rows: SheetRow[];
  totals: SheetTotals;
};

export type PayKind = "advance" | "salary";

export type PayBody = {
  staff_id: string;
  month: string;
  amount: string;
  method: ExpenseMethod;
  kind: PayKind;
  note?: string;
  client_uuid?: string;
};

export type PayResult = {
  expense: Expense;
  voucher_print: VoucherPrint | null;
  row: SheetRow;
  /** Not in payroll.md; used when the server sends it like `POST /expenses/` does. */
  voucher?: Voucher;
};

export type Payslip = {
  shop_name: string;
  address: string;
  month_label: string;
  currency_code: string;
  staff: PayrollStaff;
  pay: SheetPay | null;
  basis: SheetBasis;
  earned: string;
  bonus: string;
  deductions: string;
  paid: string;
  to_pay: string;
  locked: boolean;
  adjustments: PayAdjustment[];
  payments: PayPayment[];
  printed_at: string;
};

// ---- API ------------------------------------------------------------------------------------

type CallOpts = { method?: string; body?: unknown; headers?: Record<string, string> };

/** Admin's `api` in a shape the helpers can take (and tests can fake). */
export type PayrollApi = { call: <T>(path: string, opts?: CallOpts) => Promise<T> };

export const PAYROLL_BASE = "/payroll/";

export function fetchPayStaff(client: PayrollApi): Promise<PayStaffList> {
  return client.call<PayStaffList>(`${PAYROLL_BASE}staff/`);
}

export function saveRate(
  client: PayrollApi,
  body: { staff_id: string; pay_type: PayType; amount: string; effective_from?: string },
): Promise<PayRateRow> {
  return client.call<PayRateRow>(`${PAYROLL_BASE}rates/`, { method: "POST", body });
}

/**
 * The payroll DELETEs answer 204 with no body; the admin client reads every answer as JSON, so
 * an empty 204 comes back as a `bad_response` error with status 204: that is a success.
 */
export function okWhenNoContent<T>(p: Promise<T>): Promise<T | null> {
  return p.catch((err: unknown) => {
    if (err instanceof ApiError && err.status === 204) return null;
    throw err;
  });
}

export function deleteRate(client: PayrollApi, id: string): Promise<unknown> {
  return okWhenNoContent(client.call(`${PAYROLL_BASE}rates/${id}/`, { method: "DELETE" }));
}

/** The sheet query for a month ("" = this month on the server). */
export function sheetPath(month: string, csv = false): string {
  const qs = new URLSearchParams();
  if (month) qs.set("month", month);
  if (csv) qs.set("format", "csv");
  const s = qs.toString();
  return `${PAYROLL_BASE}sheet/${s ? `?${s}` : ""}`;
}

export function fetchSheet(client: PayrollApi, month: string): Promise<PayrollSheet> {
  return client.call<PayrollSheet>(sheetPath(month));
}

export function addAdjustment(
  client: PayrollApi,
  body: { staff_id: string; month: string; kind: PayAdjustment["kind"]; amount: string; note: string },
): Promise<PayAdjustment> {
  return client.call<PayAdjustment>(`${PAYROLL_BASE}adjustments/`, { method: "POST", body });
}

export function deleteAdjustment(client: PayrollApi, id: string): Promise<unknown> {
  return okWhenNoContent(client.call(`${PAYROLL_BASE}adjustments/${id}/`, { method: "DELETE" }));
}

export function paySalary(client: PayrollApi, body: PayBody): Promise<PayResult> {
  return client.call<PayResult>(`${PAYROLL_BASE}pay/`, {
    method: "POST",
    body,
    headers: body.client_uuid ? { "Idempotency-Key": body.client_uuid } : undefined,
  });
}

export function lockMonth(client: PayrollApi, month: string): Promise<PayrollSheet> {
  return client.call<PayrollSheet>(`${PAYROLL_BASE}months/${month}/lock/`, { method: "POST", body: {} });
}

export function unlockMonth(client: PayrollApi, month: string, reason: string): Promise<PayrollSheet> {
  return client.call<PayrollSheet>(`${PAYROLL_BASE}months/${month}/unlock/`, {
    method: "POST",
    body: { reason: reason.trim() },
  });
}

export function fetchPayslip(client: PayrollApi, staffId: string, month: string): Promise<Payslip> {
  const qs = new URLSearchParams({ staff_id: staffId, month });
  return client.call<Payslip>(`${PAYROLL_BASE}payslip/?${qs.toString()}`);
}

// ---- Pure helpers ---------------------------------------------------------------------------

export const PAY_TYPES: { id: PayType; label: string }[] = [
  { id: "monthly", label: "Monthly" },
  { id: "daily", label: "Daily" },
  { id: "hourly", label: "Hourly" },
];

export const PAY_UNIT: Record<PayType, string> = { monthly: "month", daily: "day", hourly: "hour" };

/** Salary months the sheet opens: 24 back to 24 ahead of this month. */
export const SHEET_MONTH_RANGE = 24;
export const RATE_MAX = "9999999.99";
export const ADJ_NOTE_MIN = 3;
export const ADJ_NOTE_MAX = 120;
export const UNLOCK_REASON_MIN = 3;
export const UNLOCK_REASON_MAX = 200;
export const PAY_NOTE_MAX = 120;

export type PayrollTab = "sheet" | "setup";

export const PAYROLL_TABS: { id: PayrollTab; label: string }[] = [
  { id: "sheet", label: "Salary sheet" },
  { id: "setup", label: "Pay setup" },
];

/** Money the payroll way: whole amounts without decimals ("₹15,000"), else 2 places. */
export function payMoney(amount: string | number | null | undefined, currency: string): string {
  return formatMenuMoney(amount, currency);
}

/** "₹15,000 / month", "₹600 / day", "₹80 / hour"; null when no pay is set. */
export function payLabel(pay: Pick<SheetPay, "pay_type" | "amount"> | null | undefined, currency: string): string | null {
  if (!pay) return null;
  return `${payMoney(pay.amount, currency)} / ${PAY_UNIT[pay.pay_type] ?? pay.pay_type}`;
}

export type ToPayTone = "due" | "clear" | "ahead";

/** To pay cell: "₹11,000", "₹0" or "Paid ahead ₹500" (negative to_pay). */
export function toPayLabel(toPay: string, currency: string): { text: string; tone: ToPayTone } {
  const u = moneyUnits(toPay);
  if (u < 0) return { text: `Paid ahead ${payMoney(-u / 10000, currency)}`, tone: "ahead" };
  if (u === 0) return { text: payMoney(0, currency), tone: "clear" };
  return { text: payMoney(toPay, currency), tone: "due" };
}

/** Bonus / cut cell: "+₹500 −₹200", "+₹500", "−₹200" or "—". */
export function adjustmentLabel(bonus: string, deductions: string, currency: string): string {
  const parts: string[] = [];
  if (moneyUnits(bonus) > 0) parts.push(`+${payMoney(bonus, currency)}`);
  if (moneyUnits(deductions) > 0) parts.push(`−${payMoney(deductions, currency)}`);
  return parts.length ? parts.join(" ") : "—";
}

function trimNum(s: string): string {
  if (!s || !s.includes(".")) return s || "0";
  return s.replace(/\.?0+$/, "") || "0";
}

/** Days / Hours cell: "26 days", "26 days · 2 half", "182.5 h", "—" for no pay. */
export function basisLabel(row: Pick<SheetRow, "pay" | "basis">): string {
  if (!row.pay) return "—";
  if (row.pay.pay_type === "hourly") return `${trimNum(row.basis.hours)} h`;
  const days = trimNum(row.basis.days);
  const half = moneyUnits(row.basis.half_days) > 0 ? ` · ${trimNum(row.basis.half_days)} half` : "";
  return `${days} day${days === "1" ? "" : "s"}${half}`;
}

/** Pay dialog amount: To pay when there is something to pay, else blank. */
export function defaultPayAmount(toPay: string): string {
  const u = moneyUnits(toPay);
  return u > 0 ? trimNum(String(toPay)) : "";
}

/** "2026-11" ± n months. */
export function stepMonth(ym: string, delta: number): string {
  return shiftMonth(ym, delta);
}

/** Can the stepper go `delta` from `month` within ±24 months of `thisMonth`? */
export function canStepMonth(month: string, thisMonth: string, delta: number): boolean {
  if (!thisMonth) return false;
  const next = shiftMonth(month, delta);
  return next >= shiftMonth(thisMonth, -SHEET_MONTH_RANGE) && next <= shiftMonth(thisMonth, SHEET_MONTH_RANGE);
}

/** "Nov 2026" for the stepper. */
export function shortMonth(ym: string): string {
  return monthLabel(ym, "short");
}

/** A CSV name when the server sends none. */
export function payrollCsvName(month: string): string {
  return `payroll-${month}.csv`;
}

/** "2026-11-15" → "2026-11-01" (Pay setup's default From date). */
export function firstOfMonth(ymd: string): string {
  return /^\d{4}-\d{2}/.test(ymd) ? `${ymd.slice(0, 7)}-01` : "";
}

/** The rate box: blank or a valid amount 0..9,999,999.99. */
export function rateProblem(raw: string): string | null {
  const v = raw.trim();
  if (!v) return "Enter the amount.";
  if (!/^\d*(\.\d{0,2})?$/.test(v) || v === ".") return "Numbers only, at most 2 decimals.";
  if (moneyUnits(v) > moneyUnits(RATE_MAX)) return "Too big.";
  return null;
}

export function adjustmentNoteProblem(raw: string): string | null {
  const v = raw.trim();
  if (v.length < ADJ_NOTE_MIN) return `Write the reason (at least ${ADJ_NOTE_MIN} letters).`;
  if (v.length > ADJ_NOTE_MAX) return `At most ${ADJ_NOTE_MAX} letters.`;
  return null;
}

export function unlockReasonProblem(raw: string): string | null {
  const v = raw.trim();
  if (v.length < UNLOCK_REASON_MIN) return `Write why (at least ${UNLOCK_REASON_MIN} letters).`;
  if (v.length > UNLOCK_REASON_MAX) return `At most ${UNLOCK_REASON_MAX} letters.`;
  return null;
}

/** Same amount rules as an expense (more than zero, at most the expense limit). */
export function payAmountProblem(raw: string, currency: string): string | null {
  return amountProblem(raw, undefined, currency);
}

/** The body for `POST /payroll/pay/`. */
export function buildPayBody(form: {
  staffId: string;
  month: string;
  amount: string;
  method: ExpenseMethod;
  kind: PayKind;
  note: string;
  clientUuid: string;
}): PayBody {
  const body: PayBody = {
    staff_id: form.staffId,
    month: form.month,
    amount: amountForApi(form.amount),
    method: form.method,
    kind: form.kind,
    client_uuid: form.clientUuid,
  };
  const note = form.note.trim().slice(0, PAY_NOTE_MAX);
  if (note) body.note = note;
  return body;
}

/** "Nov 2026 · locked" heading bits. */
export function sheetStatus(sheet: Pick<PayrollSheet, "locked">): string {
  return sheet.locked ? "Locked" : "Open";
}

export type PayslipRow = { label: string; value: string; strong?: boolean };

export type PayslipLines = {
  head: PayslipRow[];
  earnings: PayslipRow[];
  payments: PayslipRow[];
  final: PayslipRow;
};

const ymdRe = /^(\d{4})-(\d{2})-(\d{2})$/;

/** "2026-11-05" → "05 Nov" for payslip lines (no time zone shift: a plain date). */
export function shortDay(ymd: string): string {
  const m = ymdRe.exec(ymd);
  if (!m) return ymd;
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", timeZone: "UTC" });
}

/**
 * The payslip as label / value lines (both 80 mm and A4 draw these): staff and pay, what was
 * earned, bonus and cut lines, every payment, then To pay / Paid ahead.
 */
export function payslipLines(p: Payslip): PayslipLines {
  const cur = p.currency_code;
  const head: PayslipRow[] = [
    { label: "Staff", value: p.staff.name },
  ];
  if (p.staff.job_title) head.push({ label: "Job", value: p.staff.job_title });
  head.push({ label: "Month", value: p.month_label });
  head.push({ label: "Pay", value: payLabel(p.pay, cur) ?? "Not set" });
  if (p.pay) head.push({ label: p.pay.pay_type === "hourly" ? "Hours" : "Days", value: basisLabel(p) });

  const earnings: PayslipRow[] = [{ label: "Earned", value: payMoney(p.earned, cur) }];
  for (const a of p.adjustments) {
    const sign = a.kind === "bonus" ? "+" : "−";
    earnings.push({ label: `${a.kind === "bonus" ? "Bonus" : "Cut"}: ${a.note}`, value: `${sign}${payMoney(a.amount, cur)}` });
  }
  const gross = moneyUnits(p.earned) + moneyUnits(p.bonus) - moneyUnits(p.deductions);
  earnings.push({ label: "Total for the month", value: payMoney(gross / 10000, cur), strong: true });

  const payments: PayslipRow[] = p.payments.map((x) => ({
    label: `${shortDay(x.date)} ${x.number}${x.is_advance ? " Advance" : ""} · ${x.method.toUpperCase()}`,
    value: payMoney(x.amount, cur),
  }));
  payments.push({ label: "Paid", value: payMoney(p.paid, cur), strong: true });

  const tp = toPayLabel(p.to_pay, cur);
  const final: PayslipRow =
    tp.tone === "ahead"
      ? { label: "Paid ahead", value: payMoney(-moneyUnits(p.to_pay) / 10000, cur), strong: true }
      : { label: "To pay", value: tp.text, strong: true };
  return { head, earnings, payments, final };
}

/**
 * The salary voucher to print in the browser when the server sends none with `POST /pay/`
 * (same rows as Expenses' salary voucher).
 */
export function voucherFromPayment(e: {
  expense: Pick<Expense, "number" | "created_at_local" | "method" | "amount" | "currency_code" | "note">;
  shopName: string;
  staffName: string;
  month: string;
  givenBy: string;
}): Voucher {
  const method = e.expense.method.toUpperCase();
  const month = shortMonth(e.month);
  const rows: Voucher["rows"] = [
    { label: "Voucher", value: e.expense.number },
    { label: "Date", value: e.expense.created_at_local },
    { label: "Type", value: "SALARY" },
    { label: "Staff", value: e.staffName },
    { label: "For", value: month },
  ];
  if (e.expense.note) rows.push({ label: "Note", value: e.expense.note });
  rows.push({ label: "Paid by", value: method });
  return {
    doc: "expense_voucher",
    title: "SALARY VOUCHER",
    shop_name: e.shopName,
    address: "",
    branch_name: "",
    number: e.expense.number,
    date_local: e.expense.created_at_local,
    type: "SALARY",
    type_ml: "",
    staff_name: e.staffName,
    salary_month: month,
    paid_to: "",
    note: e.expense.note,
    method,
    amount: e.expense.amount,
    currency_code: e.expense.currency_code,
    given_by: e.givenBy,
    cancelled: false,
    cancel_reason: "",
    is_copy: false,
    rows,
    footer: [`Given by: ${e.givenBy || "Owner"}`, "Received: ________________"],
  };
}
