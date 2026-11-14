/**
 * Expenses book (docs/v2/types/expenses.md): types, the API calls every screen shares (Admin
 * › Expenses and POS › Expenses), and the pure helpers the screens draw with. Money stays a
 * decimal string from the API and is shown with the shop's `currency_code` (never a symbol).
 */

import { formatCurrency, moneyUnits, unitsToMoney } from "@/lib/money";

// ---- Shapes (expenses.md § Objects in responses) -------------------------------------------

export type ExpenseMethod = "cash" | "upi";

export type ExpensePermissions = { write: boolean; manage: boolean; salary: boolean };

export type ExpenseSettings = {
  voucher_print: boolean;
  currency_code: string;
  timezone: string;
  today: string;
  max_amount: string;
  methods: ExpenseMethod[];
  cashier_days: number;
  day_close: { on: boolean; till_open: boolean; session_id: string | null };
  permissions: ExpensePermissions;
  branch: { id: string; code: string; name: string } | null;
};

export type ExpenseType = {
  id: string;
  name: string;
  name_ml: string;
  is_salary: boolean;
  is_active: boolean;
  sort_order: number;
};

export type PersonRef = { id: string; name: string };

export type Expense = {
  id: string;
  number: string;
  branch: { id: string; code: string; name: string } | null;
  type: { id: string; name: string; name_ml: string; is_salary: boolean };
  amount: string;
  currency_code: string;
  method: ExpenseMethod;
  paid_to: string;
  note: string;
  staff: PersonRef | null;
  salary_month: string | null;
  status: "active" | "cancelled";
  created_at: string;
  created_at_local: string;
  date: string;
  created_by: PersonRef | null;
  cancelled_at: string | null;
  cancelled_at_local: string;
  cancelled_by: PersonRef | null;
  cancel_reason: string;
  till: { session_id: string; status: "open" | "closed"; business_date: string } | null;
  can_cancel: boolean;
  client_uuid: string | null;
};

export type VoucherPrint = {
  status: "queued" | "browser" | "off";
  reason: null | "printers_off" | "no_bill_printer" | "print_app_too_old";
  job_id: string | null;
  min_print_app: string;
};

export type Voucher = {
  doc: "expense_voucher";
  title: string;
  shop_name: string;
  address: string;
  branch_name: string;
  number: string;
  date_local: string;
  type: string;
  type_ml: string;
  staff_name: string;
  salary_month: string;
  paid_to: string;
  note: string;
  method: string;
  amount: string;
  currency_code: string;
  given_by: string;
  cancelled: boolean;
  cancel_reason: string;
  is_copy: boolean;
  rows: { label: string; value: string }[];
  footer: string[];
};

export type CreatedExpense = {
  expense: Expense;
  /** null on a `client_uuid` replay (no second voucher, no second print). */
  voucher_print: VoucherPrint | null;
  voucher: Voucher;
};

export type ExpenseTotals = {
  count: number;
  total: string;
  by_method: Record<ExpenseMethod, string>;
  cancelled_count: number;
  cancelled_total: string;
  includes_salary: boolean;
};

export type PaidToSuggestion = { name: string; count: number; last_used_at: string };

export type ExpenseReport = {
  date_from: string;
  date_to: string;
  timezone: string;
  currency_code: string;
  branch: { id: string; code: string; name: string } | null;
  branch_scope: "all" | "branch";
  includes_salary: boolean;
  count: number;
  total: string;
  by_method: Record<ExpenseMethod, string>;
  cancelled_count: number;
  cancelled_total: string;
  by_type: { type_id: string; name: string; name_ml: string; is_salary: boolean; count: number; total: string }[];
  by_paid_to: { paid_to: string; count: number; total: string }[];
  by_day: { date: string; count: number; total: string }[];
  sales: { net_sales_total: string; sales_total: string; credit_notes_total: string; closed_invoices: number };
  left: string;
};

export type SalaryRow = {
  staff: { id: string; name: string; role: string; is_active: boolean };
  monthly_amount: string | null;
  paid: string;
  payments: number;
  balance: string | null;
  last_paid_at: string | null;
};

export type SalarySheet = {
  month: string;
  currency_code: string;
  rows: SalaryRow[];
  totals: { monthly: string; paid: string; balance: string };
};

/** Day report (`GET /reporting/day/`) block, only while the Expenses switch is on. */
export type DayReportExpenses = {
  count: number;
  total: string;
  by_method: Record<ExpenseMethod, string>;
  includes_salary: boolean;
};

/** X / Z report lines (day-close.md). */
export type TillExpenses = {
  cash: { amount: string; count: number };
  upi: { amount: string; count: number };
  total: string;
  count: number;
};

export type TillExpenseRow = {
  number: string;
  type: string;
  method: string;
  amount: string;
  paid_to: string;
  by: string;
  at: string;
};

// ---- API (one shape for the admin and POS clients) -----------------------------------------

type CallOpts = { method?: string; body?: unknown; headers?: Record<string, string> };

/** The surface's API client: Admin's `api` / `apiEnvelope` or POS's `api` / `apiWithMeta`. */
export type ExpenseApi = {
  call: <T>(path: string, opts?: CallOpts) => Promise<T>;
  callWithMeta: <T>(path: string, opts?: CallOpts) => Promise<{ data: T; meta: Record<string, unknown> }>;
};

export const EXPENSES_BASE = "/expenses/";

export type ExpenseBody = {
  expense_type_id: string;
  amount: string;
  method: ExpenseMethod;
  paid_to: string;
  note: string;
  staff_id: string | null;
  salary_month?: string;
  client_uuid?: string;
};

export function fetchExpenseSettings(client: ExpenseApi): Promise<ExpenseSettings> {
  return client.call<ExpenseSettings>(`${EXPENSES_BASE}settings/`);
}

export function fetchExpenseTypes(client: ExpenseApi, includeInactive = false): Promise<ExpenseType[]> {
  return client.call<ExpenseType[]>(`${EXPENSES_BASE}types/${includeInactive ? "?include_inactive=1" : ""}`);
}

export async function fetchExpenses(
  client: ExpenseApi,
  query: Record<string, string>,
): Promise<{ rows: Expense[]; totals: ExpenseTotals | null }> {
  const qs = new URLSearchParams(query).toString();
  const res = await client.callWithMeta<Expense[]>(`${EXPENSES_BASE}${qs ? `?${qs}` : ""}`);
  const totals = res.meta.totals as ExpenseTotals | undefined;
  return { rows: res.data, totals: totals ?? null };
}

export function fetchPaidTo(client: ExpenseApi, typeId?: string): Promise<PaidToSuggestion[]> {
  const qs = typeId ? `?type=${encodeURIComponent(typeId)}` : "";
  return client.call<PaidToSuggestion[]>(`${EXPENSES_BASE}paid-to/${qs}`);
}

export function cancelExpense(client: ExpenseApi, id: string, reason: string): Promise<Expense> {
  return client.call<Expense>(`${EXPENSES_BASE}${id}/cancel/`, { method: "POST", body: { reason: reason.trim() } });
}

export function fetchVoucher(client: ExpenseApi, id: string): Promise<Voucher> {
  return client.call<Voucher>(`${EXPENSES_BASE}${id}/voucher/`);
}

export function reprintVoucher(
  client: ExpenseApi,
  id: string,
): Promise<{ voucher_print: VoucherPrint; voucher: Voucher }> {
  return client.call(`${EXPENSES_BASE}${id}/print/`, { method: "POST", body: {} });
}

export function fetchSalarySheet(client: ExpenseApi, month?: string): Promise<SalarySheet> {
  return client.call<SalarySheet>(`${EXPENSES_BASE}salary-sheet/${month ? `?month=${month}` : ""}`);
}

export function saveMonthlySalary(client: ExpenseApi, userId: string, amount: string | null): Promise<SalaryRow> {
  return client.call<SalaryRow>(`${EXPENSES_BASE}salary-sheet/${userId}/`, {
    method: "PUT",
    body: { monthly_amount: amount },
  });
}

export function addExpenseType(client: ExpenseApi, name: string, nameMl: string): Promise<ExpenseType> {
  return client.call<ExpenseType>(`${EXPENSES_BASE}types/`, {
    method: "POST",
    body: { name: name.trim(), name_ml: nameMl.trim() },
  });
}

export function setExpenseTypeActive(client: ExpenseApi, id: string, active: boolean): Promise<ExpenseType> {
  return client.call<ExpenseType>(`${EXPENSES_BASE}types/${id}/`, { method: "PATCH", body: { is_active: active } });
}

export function reportQuery(from: string, to: string, branch: string): string {
  const qs = new URLSearchParams();
  if (from) qs.set("from", from);
  if (to) qs.set("to", to);
  qs.set("branch", branch || "all");
  return qs.toString();
}

// ---- Pure helpers ---------------------------------------------------------------------------

export const DEFAULT_MAX_AMOUNT = "1000000.00";
export const CANCEL_REASON_MIN = 3;
export const CANCEL_REASON_MAX = 200;
export const PAID_TO_MAX = 80;
export const NOTE_MAX = 200;

/** Only digits and one dot, at most 2 decimals, as the cashier types. */
export function cleanAmountInput(raw: string): string {
  const only = raw.replace(/[^\d.]/g, "");
  const dot = only.indexOf(".");
  if (dot < 0) return only;
  return `${only.slice(0, dot + 1)}${only.slice(dot + 1).replace(/\./g, "").slice(0, 2)}`;
}

/** Why the amount can't be saved (same rules as the server), or null when it is fine. */
export function amountProblem(raw: string, max: string = DEFAULT_MAX_AMOUNT, currency = "INR"): string | null {
  const v = raw.trim();
  if (!v) return "Enter the amount first.";
  if (!/^\d*(\.\d{0,2})?$/.test(v) || v === ".") return "Amount: numbers only, at most 2 decimals.";
  const units = moneyUnits(v);
  if (units <= 0) return "Amount must be more than zero.";
  if (units > moneyUnits(max)) return `Amount can be at most ${formatCurrency(max, currency)}.`;
  return null;
}

/** "1200" → "1200.00" for the API. */
export function amountForApi(raw: string): string {
  return unitsToMoney(moneyUnits(raw.trim()));
}

export function cancelReasonProblem(raw: string): string | null {
  const v = raw.trim();
  if (v.length < CANCEL_REASON_MIN) return `Write why (at least ${CANCEL_REASON_MIN} letters).`;
  if (v.length > CANCEL_REASON_MAX) return `At most ${CANCEL_REASON_MAX} letters.`;
  return null;
}

/** Types the user may pick: active ones, Salary only with the salary right. */
export function pickableTypes(types: ExpenseType[], perms: ExpensePermissions | null | undefined): ExpenseType[] {
  return types
    .filter((t) => t.is_active && (!t.is_salary || !!perms?.salary))
    .sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name));
}

export type ExpenseTab = "book" | "report" | "salary";

/** Admin › Expenses tabs for these rights (Report = manage, Salary sheet = salary). */
export function expenseTabs(perms: ExpensePermissions | null | undefined): { id: ExpenseTab; label: string }[] {
  const tabs: { id: ExpenseTab; label: string }[] = [{ id: "book", label: "Book" }];
  if (perms?.manage) tabs.push({ id: "report", label: "Report" });
  if (perms?.salary) tabs.push({ id: "salary", label: "Salary sheet" });
  return tabs;
}

/** The body for `POST /expenses/` from the form. */
export function buildExpenseBody(form: {
  type: ExpenseType;
  amount: string;
  method: ExpenseMethod;
  paidTo: string;
  note: string;
  staffId: string;
  salaryMonth: string;
}): ExpenseBody {
  const body: ExpenseBody = {
    expense_type_id: form.type.id,
    amount: amountForApi(form.amount),
    method: form.method,
    paid_to: form.paidTo.trim().slice(0, PAID_TO_MAX),
    note: form.note.trim().slice(0, NOTE_MAX),
    staff_id: form.type.is_salary ? form.staffId || null : null,
  };
  if (form.type.is_salary && form.salaryMonth) body.salary_month = form.salaryMonth;
  return body;
}

/** Main line of a list row: "Chicken · Rahim Chicken Centre", "Salary – Raju". */
export function expenseTitle(e: Pick<Expense, "type" | "staff" | "paid_to">): string {
  let s = e.type.name;
  if (e.type.is_salary && e.staff?.name) s += ` – ${e.staff.name}`;
  if (e.paid_to) s += ` · ${e.paid_to}`;
  return s;
}

/** Second line: "V-0007 · 11:20 am · CASH · 18 kg · by Cashier". */
export function expenseMeta(e: Pick<Expense, "number" | "method" | "note" | "created_by">, time: string): string {
  const parts = [e.number, time, e.method.toUpperCase()];
  if (e.note) parts.push(e.note);
  if (e.created_by?.name) parts.push(`by ${e.created_by.name}`);
  return parts.filter(Boolean).join(" · ");
}

/** What to tell staff after a save / Print about the slip. */
export function voucherPrintNote(vp: VoucherPrint | null | undefined): string | null {
  if (!vp) return null;
  if (vp.status === "queued") return "Voucher sent to the bill printer.";
  if (vp.status === "off") return null;
  if (vp.reason === "print_app_too_old")
    return `Printing from this browser: the print app needs version ${vp.min_print_app} or newer to print vouchers.`;
  if (vp.reason === "no_bill_printer") return "Printing from this browser: no bill printer is set up.";
  if (vp.reason === "printers_off") return "Printing from this browser: printers are off for this shop.";
  return "Printing from this browser.";
}

/** The web prints the slip itself only when the server says so. */
export function shouldBrowserPrint(vp: VoucherPrint | null | undefined): boolean {
  return vp?.status === "browser";
}

export type BarRow = { key: string; name: string; nameMl: string; total: string; count: number; pct: number };

/** Report "by type" bars, most money first, widths relative to the biggest. */
export function typeBars(byType: ExpenseReport["by_type"]): BarRow[] {
  const rows = [...byType].sort((a, b) => moneyUnits(b.total) - moneyUnits(a.total));
  const max = rows.reduce((m, r) => Math.max(m, moneyUnits(r.total)), 0);
  return rows.map((r) => ({
    key: r.type_id,
    name: r.name,
    nameMl: r.name_ml,
    total: r.total,
    count: r.count,
    pct: max > 0 ? Math.round((moneyUnits(r.total) / max) * 1000) / 10 : 0,
  }));
}

/** Sales − Expenses = Left boxes; `negative` when expenses beat sales. */
export function leftSummary(report: Pick<ExpenseReport, "sales" | "total" | "left">): {
  sales: string;
  expenses: string;
  left: string;
  negative: boolean;
} {
  return {
    sales: report.sales.net_sales_total,
    expenses: report.total,
    left: report.left,
    negative: moneyUnits(report.left) < 0,
  };
}

/** By paid-to rows with a readable name for "not given". */
export function paidToRows(rows: ExpenseReport["by_paid_to"]): { label: string; total: string; count: number; blank: boolean }[] {
  return rows.map((r) => ({
    label: r.paid_to || "Not given",
    total: r.total,
    count: r.count,
    blank: !r.paid_to,
  }));
}

/** "2026-11" for a "YYYY-MM-DD" day. */
export function monthOf(ymd: string): string {
  return ymd.slice(0, 7);
}

/** Month arithmetic on "YYYY-MM". */
export function shiftMonth(ym: string, delta: number): string {
  const [y, m] = ym.split("-").map(Number);
  const d = new Date(Date.UTC(y, m - 1 + delta, 1));
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
}

/** "2026-11" → "November 2026". */
export function monthLabel(ym: string, style: "long" | "short" = "long"): string {
  const m = /^(\d{4})-(\d{2})$/.exec(ym);
  if (!m) return ym;
  return new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, 1)).toLocaleDateString("en-IN", {
    month: style,
    year: "numeric",
    timeZone: "UTC",
  });
}

/** Salary months the server accepts: 12 back to 1 ahead of this month, newest first. */
export function salaryMonthChoices(thisMonth: string): string[] {
  const out: string[] = [];
  for (let d = 1; d >= -12; d -= 1) out.push(shiftMonth(thisMonth, d));
  return out;
}

/** Balance cell tone: paid more than the month (negative) or still to pay. */
export function balanceTone(balance: string | null): "none" | "due" | "over" | "clear" {
  if (balance == null) return "none";
  const u = moneyUnits(balance);
  if (u > 0) return "due";
  if (u < 0) return "over";
  return "clear";
}

/** The monthly amount box: "" clears it, else a valid amount (≥ 0). */
export function monthlyAmountProblem(raw: string, max: string = DEFAULT_MAX_AMOUNT): string | null {
  const v = raw.trim();
  if (!v) return null;
  if (!/^\d*(\.\d{0,2})?$/.test(v) || v === ".") return "Numbers only, at most 2 decimals.";
  if (moneyUnits(v) > moneyUnits(max)) return "Too big.";
  return null;
}

/** A CSV name when the server sends none. */
export function reportCsvName(from: string, to: string): string {
  return `expenses-${from}-to-${to}.csv`;
}

/** Day close "Expenses (cash)" line shows only when the report carries the key. */
export function tillExpensesCash(cash: { expenses_cash?: string | null }): string | null {
  return cash.expenses_cash == null ? null : cash.expenses_cash;
}

/** One `expense_rows` line: "V-0007 Chicken · Rahim (Cashier)". */
export function tillExpenseLabel(row: TillExpenseRow): string {
  let s = `${row.number} ${row.type}`;
  if (row.paid_to) s += ` · ${row.paid_to}`;
  if (row.method && row.method !== "cash") s += ` · ${row.method.toUpperCase()}`;
  if (row.by) s += ` (${row.by})`;
  return s;
}

/**
 * The slip as it will print, drawn from the form before saving (approved preview: the slip
 * follows what is typed). Same rows as the server's voucher (`voucher_payload`); the number
 * and time come from the server on save.
 */
export function draftVoucher(form: {
  shopName: string;
  address: string;
  type: ExpenseType | null;
  staffName: string;
  salaryMonth: string;
  paidTo: string;
  note: string;
  method: ExpenseMethod;
  amount: string;
  currency: string;
  givenBy: string;
  dateText: string;
}): Voucher {
  const isSalary = !!form.type?.is_salary;
  const typeUp = (form.type?.name || "").toUpperCase();
  const method = form.method.toUpperCase();
  const month = isSalary && form.salaryMonth ? monthLabel(form.salaryMonth, "short") : "";
  const rows: Voucher["rows"] = [
    { label: "Voucher", value: "V-····" },
    { label: "Date", value: form.dateText },
    { label: "Type", value: typeUp || "—" },
  ];
  if (isSalary && form.staffName) {
    rows.push({ label: "Staff", value: form.staffName });
    if (month) rows.push({ label: "For", value: month });
  }
  if (form.paidTo.trim()) rows.push({ label: "Paid to", value: form.paidTo.trim() });
  if (form.note.trim()) rows.push({ label: "Note", value: form.note.trim() });
  rows.push({ label: "Paid by", value: method });
  const amount = amountProblem(form.amount) ? "0.00" : amountForApi(form.amount);
  return {
    doc: "expense_voucher",
    title: isSalary ? "SALARY VOUCHER" : "EXPENSE VOUCHER",
    shop_name: form.shopName,
    address: form.address,
    branch_name: "",
    number: "",
    date_local: form.dateText,
    type: typeUp,
    type_ml: form.type?.name_ml || "",
    staff_name: isSalary ? form.staffName : "",
    salary_month: month,
    paid_to: form.paidTo.trim(),
    note: form.note.trim(),
    method,
    amount,
    currency_code: form.currency,
    given_by: form.givenBy,
    cancelled: false,
    cancel_reason: "",
    is_copy: false,
    rows,
    footer: [`Given by: ${form.givenBy || "Staff"}`, "Received: ________________"],
  };
}

/** a − b on decimal strings, exact ("Sales − Expenses = Left" on the day report). */
export function subtractMoney(a: string | null | undefined, b: string | null | undefined): string {
  return unitsToMoney(moneyUnits(a) - moneyUnits(b));
}
