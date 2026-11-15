// Expenses book screens (docs/v2/types/expenses.md § Web).
import { createElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DayReportView } from "@/components/dayclose/DayReportView";
import { ExpenseBook } from "@/components/expenses/ExpenseBook";
import { VoucherSlip } from "@/components/expenses/VoucherSlip";
import type { DayReport } from "@/lib/dayClose";
import {
  amountForApi,
  amountProblem,
  balanceTone,
  buildExpenseBody,
  cancelReasonProblem,
  cleanAmountInput,
  draftVoucher,
  expenseMeta,
  expenseTabs,
  expenseTitle,
  leftSummary,
  monthLabel,
  monthlyAmountProblem,
  paidToRows,
  pickableTypes,
  salaryMonthChoices,
  shiftMonth,
  shouldBrowserPrint,
  subtractMoney,
  tillExpenseLabel,
  tillExpensesCash,
  typeBars,
  voucherPrintNote,
  type Expense,
  type ExpenseApi,
  type ExpensePermissions,
  type ExpenseSettings,
  type ExpenseType,
  type Voucher,
} from "@/lib/expenses";
import { featuresForPosPath, featureForAdminPath } from "@/lib/planGates";

import { flush, mount, type Mounted } from "./renderHelpers";

const T = (over: Partial<ExpenseType>): ExpenseType => ({
  id: over.name ?? "t",
  name: "Chicken",
  name_ml: "ചിക്കൻ",
  is_salary: false,
  is_active: true,
  sort_order: 10,
  ...over,
});

const TYPES: ExpenseType[] = [
  T({ id: "gas", name: "Gas", name_ml: "ഗ്യാസ്", sort_order: 70 }),
  T({ id: "chicken", name: "Chicken", sort_order: 10 }),
  T({ id: "salary", name: "Salary", name_ml: "ശമ്പളം", is_salary: true, sort_order: 80 }),
  T({ id: "old", name: "Old", is_active: false, sort_order: 5 }),
];

const OWNER: ExpensePermissions = { write: true, manage: true, salary: true };
const MANAGER: ExpensePermissions = { write: true, manage: true, salary: false };
const CASHIER: ExpensePermissions = { write: true, manage: false, salary: false };

describe("amount input", () => {
  it("keeps digits and one dot with 2 decimals", () => {
    expect(cleanAmountInput("1,200.555")).toBe("1200.55");
    expect(cleanAmountInput("12.3.4")).toBe("12.34");
    expect(cleanAmountInput("₹ 50")).toBe("50");
  });

  it("checks like the server: > 0, at most the max, 2 decimals", () => {
    expect(amountProblem("")).toMatch(/amount first/);
    expect(amountProblem("0")).toMatch(/more than zero/);
    expect(amountProblem("0.00")).toMatch(/more than zero/);
    expect(amountProblem("1.234")).toMatch(/2 decimals/);
    expect(amountProblem("1000000.01", "1000000.00", "INR")).toMatch(/at most ₹10,00,000.00/);
    expect(amountProblem("1000000")).toBeNull();
    expect(amountProblem("95.5")).toBeNull();
  });

  it("sends 2-decimal strings", () => {
    expect(amountForApi("1200")).toBe("1200.00");
    expect(amountForApi("95.5")).toBe("95.50");
  });

  it("monthly salary box: empty clears, else a valid amount", () => {
    expect(monthlyAmountProblem("")).toBeNull();
    expect(monthlyAmountProblem("12000")).toBeNull();
    expect(monthlyAmountProblem("1.999")).toMatch(/2 decimals/);
    expect(monthlyAmountProblem("2000000")).toMatch(/big/);
  });

  it("cancel reason needs 3 to 200 letters", () => {
    expect(cancelReasonProblem("  ab ")).toMatch(/at least 3/);
    expect(cancelReasonProblem("Entered twice")).toBeNull();
    expect(cancelReasonProblem("x".repeat(201))).toMatch(/200/);
  });
});

describe("rights decide what shows", () => {
  it("Salary type only with the salary right; hidden types never; list order", () => {
    expect(pickableTypes(TYPES, OWNER).map((t) => t.id)).toEqual(["chicken", "gas", "salary"]);
    expect(pickableTypes(TYPES, MANAGER).map((t) => t.id)).toEqual(["chicken", "gas"]);
    expect(pickableTypes(TYPES, CASHIER).map((t) => t.id)).toEqual(["chicken", "gas"]);
    expect(pickableTypes(TYPES, null).map((t) => t.id)).toEqual(["chicken", "gas"]);
  });

  it("tabs: Book always, Report with manage, Salary sheet with salary", () => {
    expect(expenseTabs(OWNER).map((t) => t.id)).toEqual(["book", "report", "salary"]);
    expect(expenseTabs(MANAGER).map((t) => t.id)).toEqual(["book", "report"]);
    expect(expenseTabs(CASHIER).map((t) => t.id)).toEqual(["book"]);
  });

  it("module gates: admin page and POS page follow expenses.book", () => {
    expect(featureForAdminPath("/admin/expenses")).toBe("expenses.book");
    expect(featuresForPosPath("/pos/expenses")).toEqual(["billing.pos", "expenses.book"]);
  });
});

describe("request body", () => {
  it("salary carries staff and month; others never", () => {
    const salary = TYPES[2];
    expect(
      buildExpenseBody({ type: salary, amount: "5000", method: "cash", paidTo: "", note: " adv ", staffId: "u1", salaryMonth: "2026-11" }),
    ).toEqual({
      expense_type_id: "salary",
      amount: "5000.00",
      method: "cash",
      paid_to: "",
      note: "adv",
      staff_id: "u1",
      salary_month: "2026-11",
    });
    const body = buildExpenseBody({
      type: TYPES[1],
      amount: "1200",
      method: "upi",
      paidTo: " Rahim ",
      note: "",
      staffId: "u1",
      salaryMonth: "2026-11",
    });
    expect(body.staff_id).toBeNull();
    expect(body.salary_month).toBeUndefined();
    expect(body.paid_to).toBe("Rahim");
  });
});

describe("list lines", () => {
  const e = {
    number: "V-0007",
    method: "cash",
    note: "18 kg",
    created_by: { id: "u", name: "Cashier" },
    type: { id: "c", name: "Chicken", name_ml: "", is_salary: false },
    staff: null,
    paid_to: "Rahim Chicken Centre",
  } as const;

  it("title and meta", () => {
    expect(expenseTitle(e)).toBe("Chicken · Rahim Chicken Centre");
    expect(expenseTitle({ ...e, type: { ...e.type, name: "Salary", is_salary: true }, staff: { id: "s", name: "Raju" }, paid_to: "" })).toBe(
      "Salary – Raju",
    );
    expect(expenseMeta(e, "11:20 am")).toBe("V-0007 · 11:20 am · CASH · 18 kg · by Cashier");
  });
});

describe("voucher print answer", () => {
  const vp = (status: "queued" | "browser" | "off", reason: null | "printers_off" | "no_bill_printer" | "print_app_too_old" = null) => ({
    status,
    reason,
    job_id: null,
    min_print_app: "1.2.8",
  });

  it("browser prints only when the server says browser", () => {
    expect(shouldBrowserPrint(vp("browser", "print_app_too_old"))).toBe(true);
    expect(shouldBrowserPrint(vp("queued"))).toBe(false);
    expect(shouldBrowserPrint(vp("off"))).toBe(false);
    expect(shouldBrowserPrint(null)).toBe(false);
  });

  it("explains the path in plain words", () => {
    expect(voucherPrintNote(vp("queued"))).toBe("Voucher sent to the bill printer.");
    expect(voucherPrintNote(vp("browser", "print_app_too_old"))).toMatch(/1\.2\.8 or newer/);
    expect(voucherPrintNote(vp("browser", "no_bill_printer"))).toMatch(/no bill printer/);
    expect(voucherPrintNote(vp("off"))).toBeNull();
    expect(voucherPrintNote(null)).toBeNull();
  });
});

describe("voucher slip", () => {
  let m: Mounted | null = null;
  afterEach(() => {
    m?.unmount();
    m = null;
  });

  const voucher: Voucher = {
    doc: "expense_voucher",
    title: "EXPENSE VOUCHER",
    shop_name: "Mazak Arabic Restaurant",
    address: "Kalankavu",
    branch_name: "Main",
    number: "V-0007",
    date_local: "16-11-2026 11:20",
    type: "CHICKEN",
    type_ml: "ചിക്കൻ",
    staff_name: "",
    salary_month: "",
    paid_to: "Rahim Chicken Centre",
    note: "",
    method: "CASH",
    amount: "1200.00",
    currency_code: "INR",
    given_by: "Cashier",
    cancelled: true,
    cancel_reason: "Entered twice",
    is_copy: true,
    rows: [
      { label: "Voucher", value: "V-0007" },
      { label: "Date", value: "16-11-2026 11:20" },
      { label: "Type", value: "CHICKEN" },
      { label: "Paid to", value: "Rahim Chicken Centre" },
      { label: "Paid by", value: "CASH" },
    ],
    footer: ["Given by: Cashier", "Received: ________________"],
  };

  it("draws the approved slip: shop, title, COPY / CANCELLED, rows, AMOUNT with the shop currency", () => {
    m = mount(VoucherSlip, { voucher, printable: true });
    const text = m.container.textContent ?? "";
    expect(text).toContain("MAZAK ARABIC RESTAURANT");
    expect(text).toContain("EXPENSE VOUCHER");
    expect(text).toContain("COPY");
    expect(text).toContain("CANCELLED: Entered twice");
    expect(text).toContain("Paid toRahim Chicken Centre");
    expect(text).not.toContain("ചിക്കൻ"); // Malayalam hidden until the Malayalam version module
    expect(text).toContain("AMOUNT₹1,200.00");
    expect(text).toContain("Received: ________________");
    expect(m.container.querySelector(".exp-print-root")).not.toBeNull();
    expect(m.container.querySelectorAll(".exp-slip hr").length).toBe(5);
  });

  it("only a printable slip is the print root; other currencies format as theirs", () => {
    m = mount(VoucherSlip, { voucher: { ...voucher, currency_code: "AED", cancelled: false, is_copy: false }, printable: false });
    expect(m.container.querySelector(".exp-print-root")).toBeNull();
    expect(m.container.textContent).not.toContain("₹");
    expect(m.container.textContent).toContain("AED");
  });

  it("the draft follows the form like the server's rows", () => {
    const d = draftVoucher({
      shopName: "Mazak",
      address: "",
      type: TYPES[2],
      staffName: "Raju",
      salaryMonth: "2026-11",
      paidTo: "",
      note: "advance",
      method: "upi",
      amount: "5000",
      currency: "INR",
      givenBy: "Owner",
      dateText: "now",
    });
    expect(d.title).toBe("SALARY VOUCHER");
    expect(d.rows.map((r) => `${r.label}=${r.value}`)).toEqual([
      "Voucher=V-····",
      "Date=now",
      "Type=SALARY",
      "Staff=Raju",
      "For=Nov 2026",
      "Note=advance",
      "Paid by=UPI",
    ]);
    expect(d.amount).toBe("5000.00");
    expect(d.footer[0]).toBe("Given by: Owner");
    expect(draftVoucher({ ...d, shopName: "", address: "", type: TYPES[1], staffName: "", salaryMonth: "", paidTo: "", note: "", method: "cash", amount: "abc", currency: "INR", givenBy: "", dateText: "" }).amount).toBe("0.00");
  });
});

describe("report math", () => {
  const report = {
    currency_code: "INR",
    total: "48250.00",
    left: "134150.00",
    sales: { net_sales_total: "182400.00", sales_total: "183000.00", credit_notes_total: "600.00", closed_invoices: 812 },
    by_type: [
      { type_id: "a", name: "Gas", name_ml: "ഗ്യാസ്", is_salary: false, count: 2, total: "4400.00" },
      { type_id: "b", name: "Chicken", name_ml: "ചിക്കൻ", is_salary: false, count: 9, total: "42000.00" },
      { type_id: "c", name: "Rice", name_ml: "", is_salary: false, count: 0, total: "0.00" },
    ],
  };

  it("bars: most money first, widths against the biggest", () => {
    const bars = typeBars(report.by_type);
    expect(bars.map((b) => b.name)).toEqual(["Chicken", "Gas", "Rice"]);
    expect(bars.map((b) => b.pct)).toEqual([100, 10.5, 0]);
    expect(typeBars([])).toEqual([]);
  });

  it("Sales − Expenses = Left as the server says; negative is flagged", () => {
    expect(leftSummary(report)).toEqual({ sales: "182400.00", expenses: "48250.00", left: "134150.00", negative: false });
    expect(leftSummary({ ...report, left: "-50.00" }).negative).toBe(true);
    expect(subtractMoney("182400.00", "48250.00")).toBe("134150.00");
    expect(subtractMoney("0.10", "0.30")).toBe("-0.20");
  });

  it("paid-to rows name the blank one", () => {
    expect(paidToRows([{ paid_to: "Rahim", count: 2, total: "10" }, { paid_to: "", count: 1, total: "5" }])).toEqual([
      { label: "Rahim", total: "10", count: 2, blank: false },
      { label: "Not given", total: "5", count: 1, blank: true },
    ]);
  });

  it("months and salary balance tone", () => {
    expect(shiftMonth("2026-01", -1)).toBe("2025-12");
    expect(shiftMonth("2026-12", 1)).toBe("2027-01");
    expect(monthLabel("2026-11")).toBe("November 2026");
    const choices = salaryMonthChoices("2026-11");
    expect(choices[0]).toBe("2026-12");
    expect(choices[choices.length - 1]).toBe("2025-11");
    expect(choices).toHaveLength(14);
    expect(balanceTone(null)).toBe("none");
    expect(balanceTone("7000.00")).toBe("due");
    expect(balanceTone("-4000.00")).toBe("over");
    expect(balanceTone("0.00")).toBe("clear");
  });
});

describe("Day close lines", () => {
  let m: Mounted | null = null;
  afterEach(() => {
    m?.unmount();
    m = null;
  });

  const base: DayReport = {
    kind: "x",
    generated_at: "2026-11-16T06:00:00Z",
    timezone: "Asia/Kolkata",
    currency_code: "INR",
    shop: { name: "Shop", slug: "shop" },
    branch: { id: "b", code: "main", name: "Main" },
    session: { id: "s", business_date: "2026-11-16", terminal_label: "", opened_at: "2026-11-16T03:00:00Z", opened_by: "c", period_end: "2026-11-16T06:00:00Z" },
    sales: {
      bills: 0,
      subtotal: "0.00",
      discount_total: "0.00",
      discounted_bills: 0,
      service_charge_total: "0.00",
      tax_total: "0.00",
      round_off_total: "0.00",
      net_sales: "0.00",
      tax_by_rate: [],
    },
    payments: {},
    payments_total: "0.00",
    refunds: {},
    refunds_total: "0.00",
    voids: { lines: 0, quantity: "0", value: "0.00", cancelled_orders: 0 },
    cash: { opening_float: "1000.00", cash_sales: "0.00", cash_tips: "0.00", pay_ins: "0.00", pay_outs: "0.00", cash_refunds: "0.00", expected_cash: "-200.00" },
    cash_movements: [],
    open_bills_count: 0,
    open_bills: [],
    open_orders_count: 0,
  };

  it("an older report shows no expenses line", () => {
    expect(tillExpensesCash(base.cash)).toBeNull();
    m = mount(DayReportView, { report: base });
    expect(m.container.textContent).not.toContain("Expenses");
  });

  it("shows Expenses (cash) under Pay-outs and lists expense_rows", () => {
    const report: DayReport = {
      ...base,
      cash: { ...base.cash, expenses_cash: "1200.00", expected_cash: "-200.00" },
      expenses: { cash: { amount: "1200.00", count: 1 }, upi: { amount: "300.00", count: 1 }, total: "1500.00", count: 2 },
      expense_rows: [
        { number: "V-0007", type: "Chicken", method: "cash", amount: "1200.00", paid_to: "Rahim", by: "cashier1", at: "" },
        { number: "V-0008", type: "Gas", method: "upi", amount: "300.00", paid_to: "", by: "cashier1", at: "" },
      ],
    };
    m = mount(DayReportView, { report });
    const text = m.container.textContent ?? "";
    expect(text).toContain("- Expenses (cash)₹1,200.00");
    expect(text.indexOf("- Pay-outs")).toBeLessThan(text.indexOf("- Expenses (cash)"));
    expect(text).toContain("V-0007 Chicken · Rahim (cashier1)-₹1,200.00");
    expect(text).toContain("V-0008 Gas · UPI (cashier1)");
    expect(text).toContain("Expenses total₹1,500.00");
    expect(tillExpenseLabel(report.expense_rows![0])).toBe("V-0007 Chicken · Rahim (cashier1)");
  });
});

describe("ExpenseBook rights on screen", () => {
  let m: Mounted | null = null;
  afterEach(() => {
    m?.unmount();
    m = null;
    vi.restoreAllMocks();
  });

  const settings = (permissions: ExpensePermissions): ExpenseSettings => ({
    voucher_print: true,
    currency_code: "INR",
    timezone: "Asia/Kolkata",
    today: "2026-11-16",
    max_amount: "1000000.00",
    methods: ["cash", "upi"],
    cashier_days: 2,
    day_close: { on: true, till_open: true, session_id: "s" },
    permissions,
    branch: { id: "b", code: "main", name: "Main" },
  });

  const row = (over: Partial<Expense>): Expense => ({
    id: "e1",
    number: "V-0001",
    branch: null,
    type: { id: "chicken", name: "Chicken", name_ml: "ചിക്കൻ", is_salary: false },
    amount: "640.00",
    currency_code: "INR",
    method: "cash",
    paid_to: "Kalankavu Vegetables",
    note: "",
    staff: null,
    salary_month: null,
    status: "active",
    created_at: "2026-11-16T05:00:00Z",
    created_at_local: "",
    date: "2026-11-16",
    created_by: { id: "u", name: "Cashier" },
    cancelled_at: null,
    cancelled_at_local: "",
    cancelled_by: null,
    cancel_reason: "",
    till: { session_id: "s", status: "open", business_date: "2026-11-16" },
    can_cancel: true,
    client_uuid: null,
    ...over,
  });

  function fakeClient(calls: string[]): ExpenseApi {
    const answer = (path: string): unknown => {
      calls.push(path);
      if (path.startsWith("/expenses/types/")) return TYPES;
      if (path.startsWith("/expenses/paid-to/")) return [{ name: "Rahim Chicken Centre", count: 3, last_used_at: "" }];
      if (path.startsWith("/expenses/salary-sheet/")) return { month: "2026-11", currency_code: "INR", rows: [], totals: { monthly: "0", paid: "0", balance: "0" } };
      return [];
    };
    return {
      call: async <T,>(path: string) => answer(path) as T,
      callWithMeta: async <T,>(path: string) => {
        calls.push(path);
        return {
          data: [row({}), row({ id: "e2", number: "V-0002", status: "cancelled", cancel_reason: "Entered twice", can_cancel: false })] as T,
          meta: { totals: { count: 1, total: "640.00", by_method: { cash: "640.00", upi: "0.00" }, cancelled_count: 1, cancelled_total: "640.00", includes_salary: false } },
        };
      },
    };
  }

  async function render(perms: ExpensePermissions, ownOnly = false) {
    const calls: string[] = [];
    m = mount(ExpenseBook, {
      client: fakeClient(calls),
      settings: settings(perms),
      create: vi.fn(),
      shopName: "Mazak",
      givenBy: "Cashier",
      ownOnly,
    });
    await flush();
    await flush();
    return calls;
  }

  it("cashier: no Salary chip, no Add type, no salary sheet call; own list; cancelled row struck with its reason", async () => {
    const calls = await render(CASHIER, true);
    const chips = [...m!.container.querySelectorAll(".exp-chip")].map((b) => b.textContent);
    expect(chips).toEqual(["Chicken", "Gas"]);
    expect(m!.container.textContent).not.toContain("Salary");
    expect(m!.container.textContent).not.toContain("+ Add type");
    expect(calls.some((c) => c.includes("salary-sheet"))).toBe(false);
    expect(calls.some((c) => c.includes("mine=1"))).toBe(true);
    const cancelled = m!.container.querySelector(".exp-item.is-cancelled");
    expect(cancelled?.textContent).toContain("Cancelled: Entered twice");
    expect(m!.container.textContent).toContain("Save & print voucher");
    // Only the active row can be cancelled.
    expect(m!.container.querySelectorAll('button[aria-label^="Cancel V-"]').length).toBe(1);
  });

  it("owner: Salary chip and Add type; staff list loaded", async () => {
    const calls = await render(OWNER);
    const chips = [...m!.container.querySelectorAll(".exp-chip")].map((b) => b.textContent);
    expect(chips).toContain("Salary");
    expect(chips).toContain("+ Add type");
    expect(calls.some((c) => c.includes("salary-sheet"))).toBe(true);
    expect(calls.some((c) => c.includes("mine=1"))).toBe(false);
  });
});
