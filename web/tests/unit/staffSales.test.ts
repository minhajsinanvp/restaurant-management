// Staff sales (docs/v2/types/staff-sales.md): shared staff-ref labels, report helpers, CSV rows,
// and the Admin → Reports → Staff panel (components/admin/StaffSalesPanel.tsx).
import { afterEach, describe, expect, it, vi } from "vitest";

import { StaffSalesPanel } from "@/components/admin/StaffSalesPanel";

import {
  avgBill,
  fetchStaffSales,
  orderStaffRows,
  staffReportMatches,
  staffRowName,
  staffSalesCsvRows,
  STAFF_CSV_HEADER,
  type StaffSalesReport,
  type StaffSalesRow,
} from "@/lib/admin/staffSales";
import { listBills, type ApiFn } from "@/lib/bills";
import { formatCurrency } from "@/lib/money";
import { anyHasTakenBy, NOT_RECORDED_LABEL, staffRefName, waiterLabel } from "@/lib/staffRef";

import { mount, type Mounted } from "./renderHelpers";

function staffRow(
  user: StaffSalesRow["user"],
  over: Partial<Omit<StaffSalesRow, "user">> = {},
): StaffSalesRow {
  return {
    user,
    orders: 0,
    cancelled_orders: 0,
    bills: 0,
    sales_total: "0.00",
    avg_bill: "0.00",
    tips: "0.00",
    collected: { cash: "0.00", upi: "0.00", card: "0.00" },
    collected_total: "0.00",
    ...over,
  };
}

const ANU = { id: "u-anu", username: "anu", role: "waiter", is_active: true };
const RAVI = { id: "u-ravi", username: "ravi", role: "cashier", is_active: false };

const REPORT: StaffSalesReport = {
  date_from: "2026-10-19",
  date_to: "2026-10-19",
  timezone: "Asia/Kolkata",
  currency_code: "INR",
  branch: null,
  branch_scope: "all",
  rows: [
    // Server puts "Not recorded" wherever its sales land; the UI moves it last.
    staffRow(null, { orders: 1, bills: 1, sales_total: "100.00", avg_bill: "100.00" }),
    staffRow(ANU, {
      orders: 5,
      cancelled_orders: 1,
      bills: 3,
      sales_total: "900.00",
      avg_bill: "300.00",
      tips: "20.00",
    }),
    staffRow(RAVI, {
      collected: { cash: "600.00", upi: "400.00", card: "0.00" },
      collected_total: "1000.00",
    }),
  ],
  totals: {
    orders: 6,
    cancelled_orders: 1,
    bills: 4,
    sales_total: "1000.00",
    tips: "20.00",
    collected: { cash: "600.00", upi: "400.00", card: "0.00" },
    collected_total: "1000.00",
  },
};

describe("staffRef", () => {
  it("names a staff ref, or nothing when missing / not recorded / blank", () => {
    expect(staffRefName({ id: "1", username: "anu", role: "waiter" })).toBe("anu");
    expect(staffRefName(null)).toBeNull();
    expect(staffRefName(undefined)).toBeNull();
    expect(staffRefName({ id: "1", username: "  ", role: "waiter" })).toBeNull();
  });

  it("labels the waiter only when one is recorded", () => {
    expect(waiterLabel({ id: "1", username: "anu", role: "waiter" })).toBe("Waiter: anu");
    expect(waiterLabel(null)).toBeNull();
    expect(waiterLabel(undefined)).toBeNull();
  });

  it("detects an API that records staff even when every value is null", () => {
    expect(anyHasTakenBy([{ taken_by: null }])).toBe(true);
    expect(anyHasTakenBy([{}, { taken_by: { id: "1", username: "a", role: "waiter" } }])).toBe(true);
    expect(anyHasTakenBy([{}, {}])).toBe(false);
    expect(anyHasTakenBy([])).toBe(false);
  });
});

describe("staff sales report helpers", () => {
  it("labels the null-user row Not recorded", () => {
    expect(NOT_RECORDED_LABEL).toBe("Not recorded");
    expect(staffRowName(staffRow(null))).toBe("Not recorded");
    expect(staffRowName(staffRow(ANU))).toBe("anu");
  });

  it("keeps the server order for people and moves Not recorded last", () => {
    const names = orderStaffRows(REPORT.rows).map(staffRowName);
    expect(names).toEqual(["anu", "ravi", "Not recorded"]);
  });

  it("averages a bill to 2 decimals without float drift", () => {
    expect(avgBill("1000.00", 4)).toBe("250.00");
    expect(avgBill("100.00", 3)).toBe("33.33");
    expect(avgBill("0.20", 3)).toBe("0.07");
    expect(avgBill("500.00", 0)).toBe("0.00");
  });

  it("matches the day report only for the same period and branch", () => {
    const day = { date_from: "2026-10-19", date_to: "2026-10-19", branch_scope: "all" as const, branch: null };
    expect(staffReportMatches(REPORT, day)).toBe(true);
    expect(staffReportMatches(REPORT, { ...day, date_to: "2026-10-20" })).toBe(false);
    expect(
      staffReportMatches(REPORT, {
        ...day,
        branch_scope: "branch",
        branch: { id: "b1", code: "MAIN", name: "Main" },
      }),
    ).toBe(false);
  });

  it("builds CSV rows: header, people, Not recorded last, then TOTAL", () => {
    const rows = staffSalesCsvRows(REPORT);
    expect(rows[0]).toEqual([...STAFF_CSV_HEADER]);
    expect(rows[1]).toEqual([
      "anu", "waiter", "yes", 5, 1, 3, "900.00", "300.00", "20.00", "0.00", "0.00", "0.00", "0.00",
    ]);
    expect(rows[2].slice(0, 3)).toEqual(["ravi", "cashier", "no"]);
    expect(rows[2][12]).toBe("1000.00");
    expect(rows[3].slice(0, 3)).toEqual(["Not recorded", "", ""]);
    expect(rows[4]).toEqual([
      "TOTAL", "", "", 6, 1, 4, "1000.00", "250.00", "20.00", "600.00", "400.00", "0.00", "1000.00",
    ]);
    expect(rows).toHaveLength(5);
  });

  it("fetches with the day report's query", async () => {
    const api = vi.fn(async () => REPORT) as unknown as ApiFn;
    await fetchStaffSales(api, "from=2026-10-01&to=2026-10-19&branch=all");
    expect(api).toHaveBeenCalledWith("/reporting/staff/?from=2026-10-01&to=2026-10-19&branch=all");
  });
});

describe("bill history waiter filter", () => {
  it("passes taken_by to the invoices request only when set", async () => {
    const api = vi.fn(async () => []) as unknown as ApiFn;
    await listBills(api, { status: "closed", taken_by: "u-anu" });
    await listBills(api, { status: "closed", taken_by: "none" });
    await listBills(api, { status: "closed", taken_by: "" });
    const calls = (api as unknown as { mock: { calls: [string][] } }).mock.calls.map((c) => c[0]);
    expect(calls[0]).toBe("/billing/invoices/?status=closed&taken_by=u-anu&limit=30");
    expect(calls[1]).toBe("/billing/invoices/?status=closed&taken_by=none&limit=30");
    expect(calls[2]).toBe("/billing/invoices/?status=closed&limit=30");
  });
});

describe("StaffSalesPanel", () => {
  let view: Mounted | null = null;

  afterEach(() => {
    view?.unmount();
    view = null;
  });

  const cellTexts = (tr: Element) => Array.from(tr.querySelectorAll("td")).map((td) => td.textContent?.trim());

  it("renders one row per person, Not recorded last, inactive marked, and a totals row", () => {
    view = mount(StaffSalesPanel, { report: REPORT, loading: false, error: null });
    const c = view.container;
    expect(c.querySelector("h2")?.textContent).toBe("Staff");
    expect(c.textContent).toContain("Sales go to the person who took the order");

    const heads = Array.from(c.querySelectorAll("thead th")).map((th) => th.textContent);
    expect(heads).toEqual(["Staff", "Orders", "Bills", "Sales", "Avg bill", "Tips", "Cash", "UPI", "Card", "Collected"]);

    const body = Array.from(c.querySelectorAll("tbody tr"));
    expect(body.map((tr) => tr.querySelector(".admin-staff-name")?.textContent)).toEqual([
      "anu",
      "ravi",
      "Not recorded",
    ]);
    // Inactive staff keep their history and are marked.
    expect(body[1].querySelector('.admin-status[data-status="off"]')?.textContent).toBe("inactive");
    expect(body[0].querySelector(".admin-status")).toBeNull();
    // Money in the report's currency (never a hardcoded symbol); cancelled orders under the count.
    expect(cellTexts(body[0]).slice(1, 4)).toEqual(["5 1 cancelled", "3", formatCurrency("900.00", "INR")]);
    expect(cellTexts(body[1])[9]).toBe(formatCurrency("1000.00", "INR"));

    const total = c.querySelector("tfoot tr");
    expect(total).not.toBeNull();
    const t = cellTexts(total as Element);
    expect(t[0]).toBe("Total");
    expect(t[3]).toBe(formatCurrency("1000.00", "INR"));
    expect(t[4]).toBe(formatCurrency("250.00", "INR"));
    expect(t[9]).toBe(formatCurrency("1000.00", "INR"));

    // Wide table scrolls inside a keyboard-reachable region (phone width).
    const region = c.querySelector('[role="region"]');
    expect(region?.getAttribute("aria-label")).toBe("Staff sales");
    expect(region?.getAttribute("tabindex")).toBe("0");
  });

  it("formats money with the report's currency", () => {
    view = mount(StaffSalesPanel, { report: { ...REPORT, currency_code: "AED" }, loading: false, error: null });
    const first = view.container.querySelector("tbody tr");
    expect(cellTexts(first as Element)[3]).toBe(formatCurrency("900.00", "AED"));
  });

  it("shows an empty state when nobody had activity", () => {
    view = mount(StaffSalesPanel, {
      report: { ...REPORT, rows: [] },
      loading: false,
      error: null,
    });
    expect(view.container.textContent).toContain("No staff activity");
    expect(view.container.querySelector("table")).toBeNull();
  });

  it("shows loading, then the error with its request ref", () => {
    view = mount(StaffSalesPanel, { report: null, loading: true, error: null });
    expect(view.container.querySelector('[role="status"]')?.textContent).toContain("Loading staff sales");
    view.unmount();
    view = mount(StaffSalesPanel, { report: null, loading: false, error: "Server error (Ref: req-123)" });
    expect(view.container.querySelector('[role="alert"]')?.textContent).toBe("Server error (Ref: req-123)");
    expect(view.container.querySelector("table")).toBeNull();
  });
});
