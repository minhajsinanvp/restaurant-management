import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type ApprovalCall = { action: string; opts: Record<string, unknown> | undefined };
const approvals: ApprovalCall[] = [];

// Stand-in for the PIN pad: same contract as the real helper (run, on 403 retry once with
// the approval header) without mounting the keypad.
vi.mock("@/lib/managerApproval", async (orig) => {
  const real = await orig<typeof import("@/lib/managerApproval")>();
  const { isManagerApprovalRequired } = await import("@/lib/apiCore");
  return {
    ...real,
    withManagerApproval: async (
      action: string,
      call: (h: Record<string, string>) => Promise<unknown>,
      opts?: Record<string, unknown>,
    ) => {
      approvals.push({ action, opts });
      try {
        return await call({});
      } catch (err) {
        if (!isManagerApprovalRequired(err)) throw err;
      }
      return call({ "X-Manager-Approval": "tok-1" });
    },
  };
});

import { BillNoChargeButton } from "@/components/pos/BillNoChargeButton";
import { BillSummary, TicketSubtotal } from "@/components/pos/BillSummary";
import { LineDiscountSheet } from "@/components/pos/LineDiscountSheet";
import { ReceiptView } from "@/components/pos/ReceiptView";
import { TicketLineRow } from "@/components/pos/TicketLineRow";
import { RefundSheet } from "@/components/bills/RefundSheet";
import type { Bill, InvoiceCredit } from "@/lib/bills";
import { formatCurrency } from "@/lib/money";
import { adjustmentTotals, LINE_DISCOUNT_OFFLINE_MESSAGE } from "@/lib/pos/lineDiscounts";
import type { Invoice, Order, OrderLine } from "@/lib/pos/types";
import type { Receipt } from "@/lib/receipt";

import { click, flush, mount, type Mounted } from "./renderHelpers";

Object.defineProperty(HTMLElement.prototype, "getClientRects", {
  configurable: true,
  value() {
    return [{ width: 1, height: 1 }];
  },
});

type Call = { url: string; method: string; headers: Record<string, string>; body: unknown };

function json(status: number, body: unknown) {
  return Promise.resolve(
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
}

let calls: Call[] = [];
function mockFetch(handler: (call: Call) => Promise<Response>) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init: RequestInit = {}) => {
      const call: Call = {
        url,
        method: init.method || "GET",
        headers: (init.headers || {}) as Record<string, string>,
        body: init.body ? JSON.parse(String(init.body)) : undefined,
      };
      calls.push(call);
      return handler(call);
    }),
  );
}

const PIN_NEEDED = {
  ok: false,
  data: null,
  error: { code: "manager_approval_required", message: "Manager approval required for this action." },
};

function line(extra: Partial<OrderLine> = {}): OrderLine {
  return {
    id: "l1",
    name_snapshot: "Masala Dosa",
    quantity: "2",
    unit_price: "120.00",
    status: "served",
    invoice: null,
    ...extra,
  };
}

function order(lines: OrderLine[]): Order {
  return { id: "o1", number: "ORD-0001", status: "served", table: "t1", table_label: "T1", invoice: null, lines };
}

let mounted: Mounted | null = null;

beforeEach(() => {
  approvals.length = 0;
  localStorage.setItem("meelmate.pos.tenant_slug", "democafe");
  localStorage.setItem("meelmate.pos.token", "t0ken");
});

afterEach(() => {
  mounted?.unmount();
  mounted = null;
  document.body.innerHTML = "";
  localStorage.clear();
  vi.unstubAllGlobals();
});

function buttonByText(text: string): HTMLButtonElement {
  const btn = [...document.querySelectorAll("button")].find((b) => b.textContent?.trim() === text);
  if (!btn) throw new Error(`no button "${text}"`);
  return btn as HTMLButtonElement;
}

function primary(): HTMLButtonElement {
  return document.querySelector("[data-dialog-primary]") as HTMLButtonElement;
}

function setInput(el: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
  setter?.call(el, value);
  el.dispatchEvent(new Event("input", { bubbles: true }));
}

async function settle() {
  for (let i = 0; i < 6; i += 1) await flush();
}

describe("LineDiscountSheet", () => {
  it("makes a line complimentary: reason → PIN on 403 → retry with the token and the same idempotency key", async () => {
    let posts = 0;
    const done = order([line({ discount_type: "nc", discount_value: "100", discount_reason: "Kitchen error", discount_amount: "240.00" })]);
    mockFetch(() => {
      posts += 1;
      return posts === 1 ? json(403, PIN_NEEDED) : json(200, { ok: true, data: done });
    });
    const onDone = vi.fn();
    mounted = mount(LineDiscountSheet, { line: line(), currency: "INR", onClose: vi.fn(), onDone });

    expect(document.querySelector('[role="dialog"]')).not.toBeNull();
    expect(primary().textContent).toContain("Make complimentary");
    expect(primary().disabled).toBe(true); // reason required
    click(buttonByText("Kitchen error"));
    expect(document.querySelector(".ld-preview")?.textContent).toContain("₹0.00");
    expect(document.querySelector(".ld-preview__gross")?.textContent).toContain("₹240.00");
    expect(primary().disabled).toBe(false);
    click(primary());
    await settle();

    expect(calls).toHaveLength(2);
    expect(calls[0].url).toMatch(/\/orders\/lines\/l1\/discount\/$/);
    expect(calls[0].method).toBe("POST");
    expect(calls[0].body).toEqual({ discount_type: "nc", reason: "Kitchen error" });
    expect(calls[0].headers["X-Manager-Approval"]).toBeUndefined();
    expect(calls[1].headers["X-Manager-Approval"]).toBe("tok-1");
    expect(calls[0].headers["Idempotency-Key"]).toBeTruthy();
    expect(calls[1].headers["Idempotency-Key"]).toBe(calls[0].headers["Idempotency-Key"]);
    expect(approvals[0]).toMatchObject({ action: "no_charge", opts: { objectType: "OrderLine", objectId: "l1" } });
    expect(approvals[0].opts?.amount).toBeUndefined();
    expect(onDone).toHaveBeenCalledWith(done, "Masala Dosa is complimentary");
  });

  it("percent: quick value + reason, preview of the new amount, approval bound to value + unit", async () => {
    mockFetch(() => json(200, { ok: true, data: order([line()]) }));
    const onDone = vi.fn();
    mounted = mount(LineDiscountSheet, { line: line(), currency: "INR", onClose: vi.fn(), onDone });

    click(buttonByText("% Percent off"));
    click(buttonByText("10 %"));
    click(buttonByText("Regular customer"));
    expect(document.querySelector(".ld-preview")?.textContent).toContain("₹216.00");
    expect(primary().textContent).toContain("Apply discount");
    click(primary());
    await settle();

    expect(calls[0].body).toEqual({ discount_type: "percent", discount_value: "10", reason: "Regular customer" });
    expect(approvals[0]).toMatchObject({
      action: "discount",
      opts: { objectType: "OrderLine", objectId: "l1", amount: "10", amountUnit: "percent" },
    });
    expect(onDone.mock.calls[0][1]).toBe("−10 % on Masala Dosa");
  });

  it("fixed: typed amount is capped at the line in the preview", () => {
    mockFetch(() => json(200, { ok: true, data: order([line()]) }));
    mounted = mount(LineDiscountSheet, { line: line(), currency: "INR", onClose: vi.fn(), onDone: vi.fn() });
    click(buttonByText("₹ Amount off"));
    const input = document.querySelector(".ld-value-row input") as HTMLInputElement;
    setInput(input, "500");
    expect(document.querySelector(".ld-preview")?.textContent).toContain("₹0.00");
    expect(document.body.textContent).toContain("Capped at the line value");
  });

  it("an adjusted line offers Remove (no reason, no PIN) and keeps Apply off until something changes", async () => {
    const adjusted = line({ discount_type: "percent", discount_value: "10.00", discount_reason: "Regular customer", discount_amount: "24.00" });
    mockFetch(() => json(200, { ok: true, data: order([line()]) }));
    const onDone = vi.fn();
    mounted = mount(LineDiscountSheet, { line: adjusted, currency: "INR", selfApproves: true, onClose: vi.fn(), onDone });

    expect(document.querySelector(".ld-current")?.textContent).toContain("−10 %");
    expect(primary().disabled).toBe(true);
    expect(document.body.textContent).toContain("No change yet.");
    click(buttonByText("Remove"));
    await settle();
    expect(calls[0].body).toEqual({ discount_type: "none" });
    expect(onDone.mock.calls[0][1]).toBe("Removed the discount on Masala Dosa");
  });

  it("shows the API error inside the sheet (with the request reference)", async () => {
    mockFetch(() =>
      json(400, {
        ok: false,
        data: null,
        error: { code: "validation_error", message: "Remove payments first." },
        meta: { request_id: "req-42" },
      }),
    );
    const onDone = vi.fn();
    mounted = mount(LineDiscountSheet, { line: line({ invoice: "inv1" }), currency: "INR", onClose: vi.fn(), onDone });
    click(buttonByText("Staff meal"));
    click(primary());
    await settle();
    const alert = document.querySelector('[role="dialog"] [role="alert"]');
    expect(alert?.textContent).toContain("Remove payments first.");
    expect(onDone).not.toHaveBeenCalled();
  });

  it("offline: says discounts need a connection and never calls the API", async () => {
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    mockFetch(() => json(200, { ok: true, data: order([line()]) }));
    mounted = mount(LineDiscountSheet, { line: line(), currency: "INR", onClose: vi.fn(), onDone: vi.fn() });
    await flush();
    expect(document.body.textContent).toContain(LINE_DISCOUNT_OFFLINE_MESSAGE);
    click(buttonByText("Staff meal"));
    expect(primary().disabled).toBe(true);
    expect(calls).toHaveLength(0);
  });
});

describe("TicketLineRow with an adjustment", () => {
  const money = (v: string | number | null | undefined) => formatCurrency(v, "INR");
  const base = {
    selectable: true,
    selected: false,
    selectDisabled: false,
    canChangeQty: true,
    canVoid: true,
    busy: false,
    money,
    onToggle: vi.fn(),
    onQty: vi.fn(),
    onVoid: vi.fn(),
  };

  function renderRow(props: Partial<Parameters<typeof TicketLineRow>[0]> & { line: OrderLine }) {
    return mount(TicketLineRow, { ...base, ...props });
  }

  it("shows the Complimentary chip, struck gross and the net; the action opens the sheet", () => {
    const onDiscount = vi.fn();
    mounted = renderRow({
      line: line({ discount_type: "nc", discount_value: "100", discount_reason: "Staff meal", discount_amount: "240.00" }),
      canDiscount: true,
      onDiscount,
    });
    expect(document.querySelector(".ticket-line-adj")?.textContent).toBe("Complimentary");
    expect(document.querySelector(".ticket-line-adj-reason")?.textContent).toBe("Staff meal");
    expect(document.querySelector(".ticket-line-gross")?.textContent).toContain("₹240.00");
    expect(document.querySelector(".ticket-line-price--adjusted strong")?.textContent).toContain("₹0.00");
    const btn = document.querySelector('button[aria-label^="Discount or complimentary"]') as HTMLButtonElement;
    click(btn);
    expect(onDiscount).toHaveBeenCalledTimes(1);
  });

  it("hides the action when the page says no (closed bill / role)", () => {
    mounted = renderRow({ line: line({ discount_type: "percent", discount_value: "10", discount_amount: "24.00" }) });
    expect(document.querySelector('button[aria-label^="Discount or complimentary"]')).toBeNull();
    expect(document.querySelector(".ticket-line-adj")?.textContent).toBe("−10 %");
  });
});

describe("totals with item adjustments", () => {
  const money = (v: string | number | null | undefined) => formatCurrency(v, "INR");

  it("ticket subtotal is the net, with item discount / complimentary rows", () => {
    const totals = adjustmentTotals([
      line({ discount_type: "percent", discount_value: "10", discount_amount: "24.00" }),
      line({ id: "l2", quantity: "1", unit_price: "80.00", discount_type: "nc", discount_amount: "80.00" }),
    ]);
    mounted = mount(TicketSubtotal, { totals, money });
    const text = document.body.textContent || "";
    expect(text).toContain("Items₹320.00");
    expect(text).toContain("Item discounts−₹24.00");
    expect(text).toContain("Complimentary (1 item)−₹80.00");
    expect(text).toContain("Subtotal₹216.00");
  });

  it("bill summary shows Item discounts and Complimentary before the bill discount", () => {
    const invoice: Invoice = {
      id: "inv1",
      number: "OPEN-abc",
      status: "open",
      subtotal: "320.00",
      line_discount_amount: "24.00",
      no_charge_amount: "80.00",
      discount_amount: "10.00",
      taxable_value: "206.00",
      tax_amount: "10.30",
      total: "216.00",
      currency_code: "INR",
    };
    mounted = mount(BillSummary, { invoice, amountPaid: 0, amountDue: 216 });
    const rows = [...document.querySelectorAll("li")].map((li) => li.textContent);
    const idx = (label: string) => rows.findIndex((r) => r?.startsWith(label));
    expect(rows[idx("Item discounts")]).toContain("−₹24.00");
    expect(rows[idx("Complimentary")]).toContain("−₹80.00");
    expect(idx("Item discounts")).toBeLessThan(idx("Discount"));
    expect(idx("Taxable value")).toBeGreaterThan(-1);
  });
});

describe("BillNoChargeButton", () => {
  const invoice: Invoice = {
    id: "inv1",
    number: "OPEN-abc",
    status: "open",
    subtotal: "320.00",
    tax_amount: "16.00",
    total: "336.00",
    currency_code: "INR",
    amount_paid: "0.00",
    payments: [],
  };

  it("asks an NC reason, then calls no-charge bound to the invoice", async () => {
    mockFetch(() => json(200, { ok: true, data: { ...invoice, total: "0.00", is_no_charge: true } }));
    const onDone = vi.fn();
    mounted = mount(BillNoChargeButton, { invoice, onDone });
    click(buttonByText("No charge (whole bill)"));
    click(buttonByText("Owner's guest"));
    click(primary());
    await settle();
    expect(calls[0].url).toMatch(/\/billing\/invoices\/inv1\/no-charge\/$/);
    expect(calls[0].body).toEqual({ reason: "Owner's guest" });
    expect(approvals[0]).toMatchObject({ action: "no_charge", opts: { objectType: "Invoice", objectId: "inv1" } });
    expect(onDone).toHaveBeenCalledWith("Owner's guest");
  });

  it("offline: explains instead of opening", () => {
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    mockFetch(() => json(200, { ok: true, data: null }));
    mounted = mount(BillNoChargeButton, { invoice, onDone: vi.fn() });
    click(buttonByText("No charge (whole bill)"));
    expect(document.querySelector('[role="dialog"]')).toBeNull();
    expect(document.querySelector('[role="alert"]')?.textContent).toBe(LINE_DISCOUNT_OFFLINE_MESSAGE);
  });
});

describe("ReceiptView", () => {
  function receipt(extra: Partial<Receipt> = {}): Receipt {
    return {
      shop_name: "Demo",
      shop_code: "demo",
      currency_code: "INR",
      document_type: "tax_invoice",
      document_title: "TAX INVOICE",
      is_provisional: false,
      invoice_number: "2627-0001",
      status: "closed",
      is_duplicate: false,
      reprint_count: 0,
      closed_at: null,
      issued_at: null,
      issued_at_local: "17-10-2026 07:45 PM",
      timezone: "Asia/Kolkata",
      table_label: "T1",
      order_number: "ORD-0001",
      supplier: {
        legal_name: "Demo Foods",
        trade_name: "Demo Cafe",
        branch_name: "",
        gstin: "",
        fssai_license: "",
        address_lines: [],
        state_code: "32",
        state_name: "Kerala",
        phone: "",
        tax_regime: "regular",
      },
      buyer: null,
      place_of_supply: null,
      inter_state: false,
      reverse_charge: false,
      lines: [
        {
          name: "Masala Dosa",
          hsn_sac_code: "996331",
          quantity: "2",
          unit_price: "125.00",
          amount: "250.00",
          taxable_value: "0.00",
          tax_rate: "5",
          line_total: "0.00",
          discount: { type: "nc", value: "100", reason: "Staff meal", amount: "250.00" },
        },
      ],
      subtotal: "250.00",
      no_charge_amount: "250.00",
      line_discount_amount: "0.00",
      is_no_charge: true,
      discount_amount: "0.00",
      discount_reason: "",
      service_charge: { applied: false, label: "", type: "none", value: "0", amount: "0.00" },
      taxable_value: "0.00",
      tax_summary: [],
      cgst_total: "0.00",
      sgst_total: "0.00",
      igst_total: "0.00",
      tax_amount: "0.00",
      round_off: "0.00",
      total: "0.00",
      grand_total: "0.00",
      amount_in_words: "",
      amount_paid: "0.00",
      amount_due: "0.00",
      payments: [],
      fssai_line: "",
      legend: "",
      footer: "Thank you",
      upi_qr: null,
      ...extra,
    };
  }

  it("prints the adjustment under the line, the Complimentary total and the NC banner", () => {
    mounted = mount(ReceiptView, { receipt: receipt(), paper: "80" });
    expect(document.querySelector(".rcpt-nc")?.textContent).toBe("COMPLIMENTARY — NO CHARGE");
    const adj = document.querySelector(".rcpt-adj");
    expect(adj?.textContent).toContain("Complimentary (Staff meal)");
    expect(adj?.textContent).toContain("−250.00");
    expect(document.querySelector(".rcpt-totals")?.textContent).toContain("Complimentary−₹250.00");
  });

  it("an older payload without the fields renders as before", () => {
    const r = receipt({ is_no_charge: undefined, no_charge_amount: undefined, line_discount_amount: undefined });
    r.lines = [{ ...r.lines[0], discount: undefined }];
    mounted = mount(ReceiptView, { receipt: r, paper: "58" });
    expect(document.querySelector(".rcpt-nc")).toBeNull();
    expect(document.querySelector(".rcpt-adj")).toBeNull();
  });
});

describe("RefundSheet", () => {
  it("does not offer complimentary lines (nothing to refund)", () => {
    const bill = {
      id: "inv1",
      number: "2627-0001",
      status: "closed",
      currency_code: "INR",
      subtotal: "330.00",
      tax_amount: "4.00",
      total: "84.00",
      closed_at: null,
      created_at: "2026-10-17T10:00:00Z",
      lines: [],
      payments: [],
    } as unknown as Bill;
    const credit: InvoiceCredit = {
      credit_notes: [],
      credited_total: "0.00",
      remaining_total: "84.00",
      lines: [
        {
          invoice_line_id: "a",
          name: "Masala Dosa",
          quantity: "2",
          unit_price: "125.00",
          line_total: "0.00",
          credited_quantity: "0",
          remaining_quantity: "2",
          remaining_total: "0.00",
        },
        {
          invoice_line_id: "b",
          name: "Filter Coffee",
          quantity: "2",
          unit_price: "40.00",
          line_total: "84.00",
          credited_quantity: "0",
          remaining_quantity: "2",
          remaining_total: "84.00",
        },
      ],
    };
    const api = vi.fn();
    mounted = mount(RefundSheet, { api, bill, credit, onClose: vi.fn(), onDone: vi.fn() });
    const linesRadio = document.querySelector('input[name="refund-mode"][value="lines"]') as HTMLInputElement;
    click(linesRadio);
    const rows = [...document.querySelectorAll(".bh-qty-row")].map((r) => r.textContent || "");
    expect(rows).toHaveLength(1);
    expect(rows[0]).toContain("Filter Coffee");
    expect(document.body.textContent).toContain("1 complimentary item is not listed");
  });
});
