// Payroll (docs/v2/types/payroll.md § Web) and staff with no login (staff.md § Staff with no login).
import { afterEach, describe, expect, it, vi } from "vitest";

import { PayrollSheetPanel } from "@/components/payroll/PayrollSheetPanel";
import { PayslipSheet } from "@/components/payroll/PayslipSheet";
import {
  adjustmentLabel,
  adjustmentNoteProblem,
  basisLabel,
  buildPayBody,
  canStepMonth,
  defaultPayAmount,
  firstOfMonth,
  okWhenNoContent,
  payLabel,
  payMoney,
  payrollCsvName,
  payslipLines,
  rateProblem,
  sheetPath,
  shortMonth,
  stepMonth,
  toPayLabel,
  unlockReasonProblem,
  voucherFromPayment,
  type PayrollApi,
  type PayrollSheet,
  type Payslip,
  type SheetRow,
} from "@/lib/payroll";
import { ApiError } from "@/lib/apiCore";
import { withoutOwnerOnlyLinks } from "@/lib/roles";
import {
  canSignIn,
  editStaffBody,
  newStaffBody,
  newStaffProblem,
  phoneProblem,
  staffDisplayName,
  staffSubtitle,
  type StaffUser,
} from "@/lib/staffPeople";

import { click, flush, mount, type Mounted } from "./renderHelpers";

describe("payroll money and labels", () => {
  it("shows whole amounts without decimals, with the shop's currency", () => {
    expect(payMoney("15000.00", "INR")).toBe("₹15,000");
    expect(payMoney("80.50", "INR")).toBe("₹80.50");
    expect(payMoney("600", "AED")).toContain("600");
    expect(payMoney("600", "AED")).not.toContain("₹");
  });

  it("pay label per pay type, null when not set", () => {
    expect(payLabel({ pay_type: "monthly", amount: "15000.00" }, "INR")).toBe("₹15,000 / month");
    expect(payLabel({ pay_type: "daily", amount: "600.00" }, "INR")).toBe("₹600 / day");
    expect(payLabel({ pay_type: "hourly", amount: "80.00" }, "INR")).toBe("₹80 / hour");
    expect(payLabel(null, "INR")).toBeNull();
  });

  it("to pay: due, clear, or paid ahead for a negative balance", () => {
    expect(toPayLabel("11000.00", "INR")).toEqual({ text: "₹11,000", tone: "due" });
    expect(toPayLabel("0.00", "INR")).toEqual({ text: "₹0", tone: "clear" });
    expect(toPayLabel("-500.00", "INR")).toEqual({ text: "Paid ahead ₹500", tone: "ahead" });
  });

  it("bonus / cut cell", () => {
    expect(adjustmentLabel("500.00", "200.00", "INR")).toBe("+₹500 −₹200");
    expect(adjustmentLabel("0.00", "200.00", "INR")).toBe("−₹200");
    expect(adjustmentLabel("0.00", "0.00", "INR")).toBe("—");
  });

  it("days / hours cell", () => {
    const basis = { days: "26", half_days: "2", hours: "182.50" };
    expect(basisLabel({ pay: { pay_type: "daily", amount: "600", effective_from: "2026-11-01" }, basis })).toBe(
      "26 days · 2 half",
    );
    expect(basisLabel({ pay: { pay_type: "hourly", amount: "80", effective_from: "2026-11-01" }, basis })).toBe("182.5 h");
    expect(
      basisLabel({ pay: { pay_type: "monthly", amount: "1", effective_from: "x" }, basis: { days: "1", half_days: "0", hours: "0" } }),
    ).toBe("1 day");
    expect(basisLabel({ pay: null, basis })).toBe("—");
  });

  it("pay dialog amount defaults to To pay only when there is something to pay", () => {
    expect(defaultPayAmount("11000.00")).toBe("11000");
    expect(defaultPayAmount("250.50")).toBe("250.5");
    expect(defaultPayAmount("0.00")).toBe("");
    expect(defaultPayAmount("-500.00")).toBe("");
  });
});

describe("delete answers 204 with no body", () => {
  it("treats the empty 204 as success and passes real errors on", async () => {
    await expect(okWhenNoContent(Promise.reject(new ApiError(204, "bad_response", "x")))).resolves.toBeNull();
    await expect(okWhenNoContent(Promise.reject(new ApiError(409, "month_locked", "Locked")))).rejects.toThrow("Locked");
    await expect(okWhenNoContent(Promise.resolve({ ok: 1 }))).resolves.toEqual({ ok: 1 });
  });
});

describe("months, CSV and form rules", () => {
  it("steps months across years and stays within ±24 months", () => {
    expect(stepMonth("2026-11", 1)).toBe("2026-12");
    expect(stepMonth("2026-12", 1)).toBe("2027-01");
    expect(stepMonth("2026-01", -1)).toBe("2025-12");
    expect(canStepMonth("2026-11", "2026-11", 1)).toBe(true);
    expect(canStepMonth("2028-11", "2026-11", 1)).toBe(false);
    expect(canStepMonth("2024-11", "2026-11", -1)).toBe(false);
    expect(canStepMonth("2026-11", "", 1)).toBe(false);
    expect(shortMonth("2026-11")).toBe("Nov 2026");
  });

  it("sheet path and CSV file name", () => {
    expect(sheetPath("2026-11")).toBe("/payroll/sheet/?month=2026-11");
    expect(sheetPath("2026-11", true)).toBe("/payroll/sheet/?month=2026-11&format=csv");
    expect(sheetPath("")).toBe("/payroll/sheet/");
    expect(payrollCsvName("2026-11")).toBe("payroll-2026-11.csv");
  });

  it("first of month and the rules for amount / reason boxes", () => {
    expect(firstOfMonth("2026-11-15")).toBe("2026-11-01");
    expect(rateProblem("")).toBe("Enter the amount.");
    expect(rateProblem("15000")).toBeNull();
    expect(rateProblem("0")).toBeNull();
    expect(rateProblem("1.234")).not.toBeNull();
    expect(rateProblem("99999999")).toBe("Too big.");
    expect(adjustmentNoteProblem("ok")).not.toBeNull();
    expect(adjustmentNoteProblem("Onam bonus")).toBeNull();
    expect(unlockReasonProblem("  ")).not.toBeNull();
    expect(unlockReasonProblem("Attendance fixed")).toBeNull();
  });

  it("pay body: decimals for the API, note only when written", () => {
    expect(
      buildPayBody({ staffId: "u1", month: "2026-11", amount: "500", method: "cash", kind: "advance", note: " ", clientUuid: "c1" }),
    ).toEqual({ staff_id: "u1", month: "2026-11", amount: "500.00", method: "cash", kind: "advance", client_uuid: "c1" });
    expect(
      buildPayBody({ staffId: "u1", month: "2026-11", amount: "1.5", method: "upi", kind: "salary", note: "Balance", clientUuid: "c2" })
        .note,
    ).toBe("Balance");
  });
});

const STAFF = { id: "u1", name: "Ramu K", job_title: "Cook", can_sign_in: false, role: "staff", is_active: true };

const SLIP: Payslip = {
  shop_name: "Mazak",
  address: "MG Road",
  month_label: "Nov 2026",
  currency_code: "INR",
  staff: STAFF,
  pay: { pay_type: "monthly", amount: "15000.00", effective_from: "2026-11-01" },
  basis: { days: "30", half_days: "0", hours: "0" },
  earned: "15000.00",
  bonus: "500.00",
  deductions: "200.00",
  paid: "15800.00",
  to_pay: "-500.00",
  locked: false,
  adjustments: [
    { id: "a1", kind: "bonus", amount: "500.00", note: "Onam", created_at: "" },
    { id: "a2", kind: "deduction", amount: "200.00", note: "Glass", created_at: "" },
  ],
  payments: [{ id: "p1", number: "V-0007", date: "2026-11-05", amount: "15800.00", method: "cash", note: "Advance", is_advance: true }],
  printed_at: "2026-11-30T10:00:00Z",
};

describe("payslip", () => {
  it("lines: staff, pay, earned with bonus / cut, payments, paid ahead", () => {
    const l = payslipLines(SLIP);
    expect(l.head.map((r) => r.label)).toEqual(["Staff", "Job", "Month", "Pay", "Days"]);
    expect(l.head.find((r) => r.label === "Pay")?.value).toBe("₹15,000 / month");
    expect(l.earnings.map((r) => r.value)).toEqual(["₹15,000", "+₹500", "−₹200", "₹15,300"]);
    expect(l.payments[0].label).toContain("V-0007 Advance · CASH");
    expect(l.payments.at(-1)).toEqual({ label: "Paid", value: "₹15,800", strong: true });
    expect(l.final).toEqual({ label: "Paid ahead", value: "₹500", strong: true });
    expect(payslipLines({ ...SLIP, to_pay: "1000.00" }).final.label).toBe("To pay");
  });

  let m: Mounted | null = null;
  afterEach(() => {
    m?.unmount();
    m = null;
  });

  it("prints on 80 mm or A4", () => {
    m = mount(PayslipSheet, { slip: SLIP, paper: "80mm" });
    expect(m.container.querySelector(".ss-print-root:not(.ss-a4-root)")).toBeTruthy();
    expect(m.container.textContent).toContain("PAYSLIP");
    expect(m.container.textContent).toContain("Ramu K");
    m.unmount();
    m = mount(PayslipSheet, { slip: SLIP, paper: "a4" });
    expect(m.container.querySelector(".ss-a4-root")).toBeTruthy();
  });

  it("salary voucher fallback when the server sends none", () => {
    const v = voucherFromPayment({
      expense: { number: "V-0009", created_at_local: "30 Nov 2026, 6:00 pm", method: "upi", amount: "1000.00", currency_code: "INR", note: "" },
      shopName: "Mazak",
      staffName: "Ramu K",
      month: "2026-11",
      givenBy: "Owner",
    });
    expect(v.title).toBe("SALARY VOUCHER");
    expect(v.rows.map((r) => r.label)).toEqual(["Voucher", "Date", "Type", "Staff", "For", "Paid by"]);
    expect(v.salary_month).toBe("Nov 2026");
  });
});

function sheetRow(over: Partial<SheetRow>): SheetRow {
  return {
    staff: STAFF,
    pay: { pay_type: "monthly", amount: "15000.00", effective_from: "2026-11-01" },
    rate_changed_in_month: false,
    basis: { days: "30", half_days: "0", hours: "0" },
    needs_attendance: false,
    earned: "15000.00",
    bonus: "0.00",
    deductions: "0.00",
    paid: "4000.00",
    to_pay: "11000.00",
    adjustments: [],
    payments: [],
    ...over,
  };
}

function sheet(over: Partial<PayrollSheet> = {}): PayrollSheet {
  return {
    month: "2026-11",
    month_label: "Nov 2026",
    currency_code: "INR",
    locked: false,
    locked_at: null,
    locked_by: null,
    attendance_on: false,
    rows: [
      sheetRow({ adjustments: [{ id: "a1", kind: "bonus", amount: "500.00", note: "Onam", created_at: "" }], bonus: "500.00" }),
      sheetRow({
        staff: { ...STAFF, id: "u2", name: "Sita", can_sign_in: true, job_title: "" , role: "cashier" },
        pay: { pay_type: "daily", amount: "600.00", effective_from: "2026-11-01" },
        needs_attendance: true,
        earned: "0.00",
        paid: "500.00",
        to_pay: "-500.00",
      }),
      sheetRow({ staff: { ...STAFF, id: "u3", name: "Babu" }, pay: null, earned: "0.00", paid: "0.00", to_pay: "0.00" }),
    ],
    totals: { earned: "15000.00", bonus: "500.00", deductions: "0.00", paid: "4500.00", to_pay: "11000.00" },
    ...over,
  };
}

describe("PayrollSheetPanel", () => {
  let m: Mounted | null = null;
  afterEach(() => {
    m?.unmount();
    m = null;
  });

  async function render(data: PayrollSheet) {
    const calls: string[] = [];
    const client: PayrollApi = {
      call: async <T,>(path: string) => {
        calls.push(path);
        return data as T;
      },
    };
    const onSetPay = vi.fn();
    m = mount(PayrollSheetPanel, { client, shopName: "Mazak", givenBy: "Owner", onSetPay });
    await flush();
    await flush();
    return { calls, onSetPay };
  }

  it("draws the month, rows, pills, paid ahead, set pay and needs attendance", async () => {
    const { calls, onSetPay } = await render(sheet());
    expect(calls[0]).toBe("/payroll/sheet/");
    const text = m!.container.textContent ?? "";
    expect(text).toContain("Salary sheet · Nov 2026");
    expect(text).toContain("₹15,000 / month");
    expect(text).toContain("Paid ahead ₹500");
    expect(text).toContain("Needs attendance");
    expect(text).toContain("Lock month");
    expect(m!.container.querySelectorAll(".pay-pill")).toHaveLength(2);
    // Remove ✕ on an open month.
    expect(m!.container.querySelector('button[aria-label="Remove bonus Onam"]')).toBeTruthy();
    const setPay = [...m!.container.querySelectorAll("button")].find((b) => b.textContent === "Set pay");
    click(setPay!);
    expect(onSetPay).toHaveBeenCalledWith("u3");
  });

  it("locked month: Unlock, no + Bonus / cut, no remove ✕; Pay still there", async () => {
    await render(sheet({ locked: true, locked_by: "Owner" }));
    const text = m!.container.textContent ?? "";
    expect(text).toContain("Unlock");
    expect(text).not.toContain("+ Bonus / cut");
    expect(m!.container.querySelector('button[aria-label="Remove bonus Onam"]')).toBeNull();
    expect([...m!.container.querySelectorAll("button")].filter((b) => b.textContent === "Pay")).toHaveLength(3);
  });

  it("empty sheet says how to add staff", async () => {
    await render(sheet({ rows: [] }));
    expect(m!.container.textContent).toContain("No staff yet");
  });
});

describe("staff with no login", () => {
  const base: StaffUser = {
    id: "u1",
    username: "ramu-k",
    email: "",
    role: "staff",
    is_active: true,
    date_joined: "",
    full_name: "Ramu K",
    job_title: "Cook",
    can_sign_in: false,
  };

  it("display name, subtitle and login flag", () => {
    expect(staffDisplayName(base)).toBe("Ramu K");
    expect(staffDisplayName({ username: "cashier", full_name: "" })).toBe("cashier");
    expect(staffDisplayName({ display_name: "Sita", username: "sita" })).toBe("Sita");
    expect(canSignIn(base)).toBe(false);
    expect(canSignIn({})).toBe(true);
    expect(staffSubtitle(base)).toBe("Cook");
    expect(staffSubtitle({ ...base, can_sign_in: true, role: "cashier" })).toBe("cashier · Cook");
  });

  it("add staff without login sends only name, phone, job", () => {
    const f = { canSignIn: false, fullName: " Ramu ", phone: "", job: "Cook", username: "x", password: "y", role: "waiter" };
    expect(newStaffProblem(f)).toBeNull();
    expect(newStaffBody(f)).toEqual({ can_sign_in: false, full_name: "Ramu", job_title: "Cook" });
    expect(newStaffProblem({ ...f, fullName: "" })).toBe("Write the name.");
    const withLogin = { ...f, canSignIn: true, username: "ramu", password: "12345678" };
    expect(newStaffBody(withLogin)).toEqual({
      username: "ramu",
      password: "12345678",
      role: "waiter",
      full_name: "Ramu",
      job_title: "Cook",
    });
    expect(newStaffProblem({ ...withLogin, password: "short" })).toContain("at least 8");
    expect(newStaffProblem({ ...withLogin, fullName: "" })).toBeNull();
  });

  it("phone rules", () => {
    expect(phoneProblem("")).toBeNull();
    expect(phoneProblem("+91 98470-12345")).toBeNull();
    expect(phoneProblem("98470x")).not.toBeNull();
    expect(phoneProblem("1".repeat(21))).not.toBeNull();
  });

  it("edit sends only changes; never username / role for a no-login person", () => {
    expect(editStaffBody(base, { fullName: "Ramu K", phone: "", job: "Cleaner", username: "new", role: "manager" })).toEqual({
      job_title: "Cleaner",
    });
    const login = { ...base, can_sign_in: true, role: "cashier" };
    expect(editStaffBody(login, { fullName: "Ramu K", phone: "", job: "Cook", username: "ramu2", role: "waiter" })).toEqual({
      username: "ramu2",
      role: "waiter",
    });
  });
});

describe("owner-only sidebar links", () => {
  const groups = [
    { label: "Team", links: [{ href: "/admin/staff" }, { href: "/admin/payroll" }] },
    { label: "Only payroll", links: [{ href: "/admin/payroll" }] },
  ];

  it("hides Payroll from a manager, keeps it for the owner", () => {
    expect(withoutOwnerOnlyLinks(groups, "owner")).toBe(groups);
    const manager = withoutOwnerOnlyLinks(groups, "manager");
    expect(manager).toHaveLength(1);
    expect(manager[0].links.map((l) => l.href)).toEqual(["/admin/staff"]);
  });
});
