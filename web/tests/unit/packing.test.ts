// Packing charge on parcel orders (docs/v2/types/packing-charge.md): pure helpers, ticket /
// bill / receipt / day-report rows, and the Parcel chip (real outbox on fake-indexeddb).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DayReportView } from "@/components/dayclose/DayReportView";
import { BillSummary, TicketSubtotal } from "@/components/pos/BillSummary";
import { ParcelToggle, type ParcelOutcome } from "@/components/pos/ParcelToggle";
import { ReceiptView } from "@/components/pos/ReceiptView";
import type { DayReport } from "@/lib/dayClose";
import { formatCurrency } from "@/lib/money";
import { adjustmentTotals } from "@/lib/pos/lineDiscounts";
import { offlineDb } from "@/lib/pos/offline/db";
import { listOutboxJobs } from "@/lib/pos/offline/outbox";
import {
  hasPacking,
  invoicePacking,
  isParcelOrder,
  itemPackingCharge,
  lineCarriesPacking,
  PARCEL_BILL_SYNC_MESSAGE,
  PARCEL_JOB_KIND,
  PARCEL_NO_BILLING_MESSAGE,
  PARCEL_OPEN_BILL_OFFLINE_MESSAGE,
  packingChargeError,
  packingChargeInput,
  packingChargeValue,
  parcelMessage,
  parcelRequest,
  parcelRoute,
  previewTicketPacking,
  shopChargesPacking,
} from "@/lib/pos/packing";
import { setSession } from "@/lib/pos/session";
import type { Invoice, Order, OrderLine } from "@/lib/pos/types";
import type { Receipt } from "@/lib/receipt";

import { click, flush, mount, type Mounted } from "./renderHelpers";

const money = (v: string | number | null | undefined) => formatCurrency(v, "INR");

const O1 = "11111111-1111-4111-8111-111111111111";
const BIRYANI = "m-biryani";
const CURRY = "m-curry";
const TEA = "m-tea";
const MENU = [
  { id: BIRYANI, packing_charge: "5.00" },
  { id: CURRY, packing_charge: "2.35" },
  { id: TEA },
];

function line(extra: Partial<OrderLine> = {}): OrderLine {
  return {
    id: "l1",
    menu_item: BIRYANI,
    name_snapshot: "Chicken Biryani",
    quantity: "2",
    unit_price: "180.00",
    status: "served",
    invoice: null,
    ...extra,
  };
}

function order(extra: Partial<Order> = {}): Order {
  return {
    id: O1,
    number: "ORD-0007",
    status: "open",
    table: null,
    table_label: "Takeaway",
    invoice: null,
    lines: [line()],
    ...extra,
  };
}

describe("shop setting and order defaults", () => {
  it("packing is on only when the shop says so (older API → off)", () => {
    expect(shopChargesPacking({ packing_charge_enabled: true })).toBe(true);
    expect(shopChargesPacking({ packing_charge_enabled: false })).toBe(false);
    expect(shopChargesPacking({})).toBe(false);
    expect(shopChargesPacking(null)).toBe(false);
    expect(shopChargesPacking({ packing_charge_enabled: "true" })).toBe(false);
  });

  it("is_parcel wins; missing → takeaway is a parcel, dine-in is not", () => {
    expect(isParcelOrder({ table: null })).toBe(true);
    expect(isParcelOrder({ table: "t1" })).toBe(false);
    expect(isParcelOrder({ table: null, is_parcel: false })).toBe(false);
    expect(isParcelOrder({ table: "t1", is_parcel: true })).toBe(true);
  });

  it("item packing charge is never negative and defaults to 0.00", () => {
    expect(itemPackingCharge({ packing_charge: "5" })).toBe("5.00");
    expect(itemPackingCharge({ packing_charge: "2.5" })).toBe("2.50");
    expect(itemPackingCharge({ packing_charge: "-3" })).toBe("0.00");
    expect(itemPackingCharge({})).toBe("0.00");
    expect(itemPackingCharge(undefined)).toBe("0.00");
  });
});

describe("previewTicketPacking", () => {
  const on = { parcel: true, enabled: true };

  it("is Σ qty × item packing_charge, exact (no float drift)", () => {
    const lines = [line(), line({ id: "l2", menu_item: CURRY, quantity: "3" })];
    // 2 × 5.00 + 3 × 2.35 = 17.05 (3 × 2.35 in floats is 7.050000000000001)
    expect(previewTicketPacking(lines, MENU, on)).toBe("17.05");
  });

  it("skips void and complimentary lines, items without a charge and unknown items", () => {
    const lines = [
      line({ id: "void", status: "void" }),
      line({ id: "nc", discount_type: "nc", discount_amount: "360.00" }),
      line({ id: "pct", discount_type: "percent", discount_value: "10", discount_amount: "36.00" }),
      line({ id: "tea", menu_item: TEA }),
      line({ id: "gone", menu_item: "m-removed" }),
      line({ id: "old", menu_item: undefined }),
    ];
    // Only the percent-discounted line: item discounts never reduce packing.
    expect(previewTicketPacking(lines, MENU, on)).toBe("10.00");
    expect(lineCarriesPacking({ status: "void" })).toBe(false);
    expect(lineCarriesPacking({ status: "served", discount_type: "nc" })).toBe(false);
    expect(lineCarriesPacking({ status: "pending", discount_type: "fixed" })).toBe(true);
  });

  it("is 0 when the order isn't a parcel or the shop has packing off", () => {
    expect(previewTicketPacking([line()], MENU, { parcel: false, enabled: true })).toBe("0.00");
    expect(previewTicketPacking([line()], MENU, { parcel: true, enabled: false })).toBe("0.00");
    expect(previewTicketPacking([], MENU, on)).toBe("0.00");
  });

  it("handles a fractional quantity like the line maths", () => {
    expect(previewTicketPacking([line({ quantity: "1.5" })], MENU, on)).toBe("7.50");
  });
});

describe("server amounts", () => {
  it("invoicePacking reads packing_charge_amount; missing / not applied → 0", () => {
    expect(invoicePacking({ packing_applied: true, packing_charge_amount: "17.05" })).toBe("17.05");
    expect(invoicePacking({ packing_charge_amount: "8.00" })).toBe("8.00");
    expect(invoicePacking({ packing_applied: false, packing_charge_amount: "8.00" })).toBe("0.00");
    expect(invoicePacking({})).toBe("0.00");
    expect(hasPacking("0.00")).toBe(false);
    expect(hasPacking("0.01")).toBe(true);
    expect(hasPacking(undefined)).toBe(false);
  });
});

describe("Parcel routing", () => {
  it("queues without a bill; open bill is online only; an unsynced estimate waits", () => {
    expect(parcelRoute({ openBill: false, provisionalBill: false, online: true })).toBe("queue");
    expect(parcelRoute({ openBill: false, provisionalBill: false, online: false })).toBe("queue");
    expect(parcelRoute({ openBill: true, provisionalBill: false, online: true })).toBe("online");
    expect(parcelRoute({ openBill: true, provisionalBill: false, online: false })).toBe("offline_blocked");
    expect(parcelRoute({ openBill: true, provisionalBill: true, online: false })).toBe("offline_blocked");
    expect(parcelRoute({ openBill: true, provisionalBill: true, online: true })).toBe("sync_blocked");
  });

  it("builds the outbox-ready request scoped to the order", () => {
    expect(parcelRequest(O1, false)).toEqual({
      path: `/orders/${O1}/parcel/`,
      method: "POST",
      body: { is_parcel: false },
      kind: "order.parcel",
      scope: O1,
    });
  });

  it("words the staff note", () => {
    expect(parcelMessage(true, true)).toBe("Parcel — packing charge added");
    expect(parcelMessage(false, true)).toBe("Not a parcel — no packing charge");
    expect(parcelMessage(true, true, true)).toBe("Offline — parcel on queued. Syncs when online.");
  });
});

describe("admin packing charge field", () => {
  it("accepts blank, 0 and money ≥ 0 with up to 2 decimals", () => {
    for (const ok of ["", " ", "0", "5", "2.5", "2.50", "10.00"]) expect(packingChargeError(ok)).toBeNull();
    expect(packingChargeError("-1")).toBe("Packing charge can't be negative.");
    for (const bad of ["abc", "2.555", "5.", "1,000", "₹5"]) {
      expect(packingChargeError(bad)).toBe("Enter an amount like 5 or 2.50 (0 for none).");
    }
  });

  it("sends 2-dp money and shows existing values without trailing zeros", () => {
    expect(packingChargeValue("")).toBe("0.00");
    expect(packingChargeValue("5")).toBe("5.00");
    expect(packingChargeValue(" 2.5 ")).toBe("2.50");
    expect(packingChargeInput({ packing_charge: "5.00" })).toBe("5");
    expect(packingChargeInput({ packing_charge: "2.50" })).toBe("2.5");
    expect(packingChargeInput({ packing_charge: "0.00" })).toBe("");
    expect(packingChargeInput({})).toBe("");
  });
});

let mounted: Mounted | null = null;

afterEach(() => {
  mounted?.unmount();
  mounted = null;
  document.body.innerHTML = "";
});

describe("totals rows", () => {
  it("ticket subtotal adds a Packing charge row and includes it in the subtotal", () => {
    const totals = adjustmentTotals([line()]);
    mounted = mount(TicketSubtotal, { totals, money, packing: "10.00" });
    const text = document.body.textContent || "";
    expect(text).toContain("Items₹360.00");
    expect(text).toContain("Packing charge+₹10.00");
    expect(text).toContain("Subtotal₹370.00");
  });

  it("ticket subtotal without packing renders as before", () => {
    mounted = mount(TicketSubtotal, { totals: adjustmentTotals([line()]), money });
    expect(document.querySelector(".ticket-subtotal__rows")).toBeNull();
    expect(document.body.textContent).toContain("Subtotal₹360.00");
  });

  it("bill summary shows the server packing after service charge, before taxable value", () => {
    const invoice: Invoice = {
      id: "inv1",
      number: "OPEN-abc",
      status: "open",
      subtotal: "360.00",
      service_charge_amount: "18.00",
      packing_applied: true,
      packing_charge_amount: "10.00",
      taxable_value: "388.00",
      tax_amount: "19.40",
      total: "407.00",
      currency_code: "INR",
    };
    mounted = mount(BillSummary, { invoice, amountPaid: 0, amountDue: 407 });
    const rows = [...document.querySelectorAll("li")].map((li) => li.textContent || "");
    const idx = (label: string) => rows.findIndex((r) => r.startsWith(label));
    expect(rows[idx("Packing charge")]).toBe("Packing charge+₹10.00");
    expect(idx("Service charge")).toBeLessThan(idx("Packing charge"));
    expect(idx("Packing charge")).toBeLessThan(idx("Taxable value"));
    expect(rows[idx("Taxable value")]).toContain("₹388.00");
  });

  it("bill summary: packing alone still shows the taxable value; no packing → no row", () => {
    const base: Invoice = {
      id: "inv1",
      number: "OPEN-abc",
      status: "open",
      subtotal: "360.00",
      taxable_value: "370.00",
      tax_amount: "18.50",
      total: "389.00",
      currency_code: "INR",
      packing_charge_amount: "10.00",
    };
    mounted = mount(BillSummary, { invoice: base, amountPaid: 0, amountDue: 389 });
    expect(document.body.textContent).toContain("Taxable value₹370.00");
    mounted.unmount();
    mounted = mount(BillSummary, {
      invoice: { ...base, packing_charge_amount: undefined, taxable_value: "360.00" },
      amountPaid: 0,
      amountDue: 378,
    });
    expect(document.body.textContent).not.toContain("Packing charge");
    expect(document.body.textContent).not.toContain("Taxable value");
  });
});

describe("ReceiptView packing row", () => {
  function receipt(extra: Partial<Receipt> = {}): Receipt {
    return {
      shop_name: "Demo",
      shop_code: "demo",
      currency_code: "INR",
      document_type: "tax_invoice",
      document_title: "TAX INVOICE",
      is_provisional: false,
      invoice_number: "2627-0009",
      status: "closed",
      is_duplicate: false,
      reprint_count: 0,
      closed_at: null,
      issued_at: null,
      issued_at_local: "17-10-2026 07:45 PM",
      timezone: "Asia/Kolkata",
      table_label: "",
      order_number: "ORD-0007",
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
          name: "Chicken Biryani",
          hsn_sac_code: "996331",
          quantity: "2",
          unit_price: "180.00",
          amount: "360.00",
          taxable_value: "370.00",
          tax_rate: "5",
          line_total: "388.50",
          packing_amount: "10.00",
        },
      ],
      subtotal: "360.00",
      discount_amount: "0.00",
      discount_reason: "",
      service_charge: { applied: true, label: "Service charge (voluntary)", type: "fixed", value: "0", amount: "0.00" },
      packing_charge_amount: "10.00",
      taxable_value: "370.00",
      tax_summary: [],
      cgst_total: "9.25",
      sgst_total: "9.25",
      igst_total: "0.00",
      tax_amount: "18.50",
      round_off: "0.50",
      total: "389.00",
      grand_total: "389.00",
      amount_in_words: "",
      amount_paid: "389.00",
      amount_due: "0.00",
      payments: [],
      fssai_line: "",
      legend: "",
      footer: "Thank you",
      upi_qr: null,
      ...extra,
    };
  }

  function totalsRows(): string[] {
    const block = document.querySelector(".rcpt-totals");
    return [...(block?.children ?? [])].map((d) => d.textContent || "");
  }

  it("prints Packing charge after service charge and before taxable value", () => {
    mounted = mount(ReceiptView, { receipt: receipt(), paper: "80" });
    const rows = totalsRows();
    const idx = (label: string) => rows.findIndex((r) => r.startsWith(label));
    expect(rows[idx("Packing charge")]).toBe("Packing charge₹10.00");
    expect(idx("Service charge")).toBeLessThan(idx("Packing charge"));
    expect(idx("Packing charge")).toBeLessThan(idx("Taxable value"));
  });

  it("no row when 0 or missing (older payload)", () => {
    mounted = mount(ReceiptView, { receipt: receipt({ packing_charge_amount: "0.00" }), paper: "58" });
    expect(totalsRows().some((r) => r.startsWith("Packing"))).toBe(false);
    mounted.unmount();
    mounted = mount(ReceiptView, { receipt: receipt({ packing_charge_amount: undefined }), paper: "58" });
    expect(totalsRows().some((r) => r.startsWith("Packing"))).toBe(false);
  });
});

describe("DayReportView packing row", () => {
  function report(sales: Partial<DayReport["sales"]> = {}): DayReport {
    return {
      kind: "x",
      generated_at: "2026-10-17T14:00:00Z",
      timezone: "Asia/Kolkata",
      currency_code: "INR",
      shop: { name: "Demo Cafe", slug: "democafe" },
      branch: { id: "b1", code: "MAIN", name: "Demo Cafe" },
      session: {
        id: "s1",
        business_date: "2026-10-17",
        terminal_label: "Till 1",
        opened_at: "2026-10-17T04:00:00Z",
        opened_by: "cashier",
        period_end: "2026-10-17T14:00:00Z",
      },
      sales: {
        bills: 3,
        subtotal: "1000.00",
        discount_total: "0.00",
        discounted_bills: 0,
        service_charge_total: "0.00",
        tax_total: "50.00",
        round_off_total: "0.00",
        net_sales: "1050.00",
        tax_by_rate: [],
        ...sales,
      },
      payments: {},
      payments_total: "1050.00",
      refunds: {},
      refunds_total: "0.00",
      voids: { lines: 0, quantity: "0", value: "0.00", cancelled_orders: 0 },
      cash: {
        opening_float: "0.00",
        cash_sales: "0.00",
        cash_tips: "0.00",
        pay_ins: "0.00",
        pay_outs: "0.00",
        cash_refunds: "0.00",
        expected_cash: null,
      },
      cash_movements: [],
      open_bills_count: 0,
      open_bills: [],
      open_orders_count: 0,
    };
  }

  const rowText = () => [...document.querySelectorAll(".dc-row")].map((r) => r.textContent || "");

  it("shows Packing charges when the key is present (even 0)", () => {
    mounted = mount(DayReportView, { report: report({ packing: "45.00" }) });
    expect(rowText()).toContain("Packing charges₹45.00");
    mounted.unmount();
    mounted = mount(DayReportView, { report: report({ packing: "0.00" }) });
    expect(rowText()).toContain("Packing charges₹0.00");
  });

  it("older reports without the key keep their layout", () => {
    mounted = mount(DayReportView, { report: report() });
    expect(rowText().some((r) => r.startsWith("Packing"))).toBe(false);
  });
});

describe("ParcelToggle", () => {
  type Call = { path: string; method: string; body: unknown; headers: Record<string, string> };
  let calls: Call[] = [];
  let responder: (c: Call) => Response = () => ok({});

  function ok(data: unknown): Response {
    return new Response(JSON.stringify({ ok: true, data }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }
  function fail(status: number, code: string, message: string): Response {
    return new Response(JSON.stringify({ ok: false, error: { code, message }, meta: { request_id: "req-7" } }), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  }

  beforeEach(async () => {
    localStorage.clear();
    setSession("democafe", "tok-a", { id: "user-a", email: "a@democafe.test", role: "cashier" });
    calls = [];
    responder = () => ok({});
    await offlineDb.outbox.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit = {}) => {
        const c: Call = {
          path: String(url).replace(/^.*\/api\/v1/, ""),
          method: init.method || "GET",
          body: init.body ? JSON.parse(String(init.body)) : undefined,
          headers: (init.headers || {}) as Record<string, string>,
        };
        calls.push(c);
        return responder(c);
      }),
    );
  });

  afterEach(() => {
    localStorage.clear();
    vi.unstubAllGlobals();
  });

  async function settle() {
    for (let i = 0; i < 6; i += 1) await flush();
  }

  function render(props: { order?: Order; openInvoice?: Pick<Invoice, "id" | "number"> | null; disabled?: boolean; blockedReason?: string | null } = {}) {
    const onOptimistic = vi.fn();
    const onBillPending = vi.fn();
    const onSaved = vi.fn<(o: ParcelOutcome) => void>();
    mounted = mount(ParcelToggle, {
      order: props.order ?? order(),
      openInvoice: props.openInvoice ?? null,
      disabled: props.disabled,
      blockedReason: props.blockedReason,
      onOptimistic,
      onBillPending,
      onSaved,
    });
    const chip = document.querySelector<HTMLButtonElement>(".parcel-chip") as HTMLButtonElement;
    return { chip, onOptimistic, onBillPending, onSaved };
  }

  it("open bill + a role that can't bill: shows the reason and sends nothing", async () => {
    const { chip, onOptimistic } = render({
      openInvoice: { id: "inv-1", number: "OPEN-1" },
      blockedReason: PARCEL_NO_BILLING_MESSAGE,
    });
    expect(chip.getAttribute("aria-disabled")).toBe("true");
    expect(document.body.textContent).toContain(PARCEL_NO_BILLING_MESSAGE);
    click(chip);
    await settle();
    expect(calls).toHaveLength(0);
    expect(onOptimistic).not.toHaveBeenCalled();
  });

  it("is a 48px-class chip with aria-pressed from the order (takeaway default on)", () => {
    const { chip } = render();
    expect(chip.textContent).toBe("Parcel");
    expect(chip.classList.contains("pay-chip")).toBe(true);
    expect(chip.getAttribute("aria-pressed")).toBe("true");
    expect(chip.classList.contains("is-active")).toBe(true);
    mounted?.unmount();
    const dineIn = render({ order: order({ table: "t1", table_label: "T1" }) });
    expect(dineIn.chip.getAttribute("aria-pressed")).toBe("false");
  });

  it("no bill: flips optimistically and posts through the outbox path with an Idempotency-Key", async () => {
    const saved = order({ is_parcel: false });
    responder = () => ok(saved);
    const { chip, onOptimistic, onSaved, onBillPending } = render();
    click(chip);
    await settle();
    expect(onOptimistic).toHaveBeenCalledWith(false);
    expect(calls).toHaveLength(1);
    expect(calls[0].path).toBe(`/orders/${O1}/parcel/`);
    expect(calls[0].method).toBe("POST");
    expect(calls[0].body).toMatchObject({ is_parcel: false });
    expect(calls[0].headers["Idempotency-Key"]).toBeTruthy();
    expect(onSaved).toHaveBeenCalledWith({ kind: "saved", order: saved, isParcel: false, invoiceId: null });
    expect(onBillPending).not.toHaveBeenCalled();
  });

  it("no bill, offline: queues kind order.parcel scoped to the order", async () => {
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    const { chip, onOptimistic, onSaved } = render({ order: order({ is_parcel: false }) });
    click(chip);
    await settle();
    expect(calls).toHaveLength(0);
    expect(onOptimistic).toHaveBeenCalledWith(true);
    const [job] = await listOutboxJobs();
    expect(job).toMatchObject({
      kind: PARCEL_JOB_KIND,
      path: `/orders/${O1}/parcel/`,
      scope: [O1],
      body: { is_parcel: true },
    });
    expect(onSaved).toHaveBeenCalledWith({ kind: "queued", isParcel: true });
  });

  it("server refusal reverts the optimistic flip and shows the message with the request id", async () => {
    responder = () => fail(400, "validation_error", "Order is not active.");
    const { chip, onOptimistic, onSaved } = render();
    click(chip);
    await settle();
    expect(onOptimistic.mock.calls).toEqual([[false], [true]]);
    expect(onSaved).not.toHaveBeenCalled();
    expect(document.querySelector('.parcel-toggle__msg[role="alert"]')?.textContent).toBe(
      "Order is not active. (Ref: req-7)",
    );
    expect(await listOutboxJobs()).toHaveLength(0);
  });

  it("open bill online: calls the API directly, holds bill actions and asks for an invoice refetch", async () => {
    const saved = order({ is_parcel: false, invoice: "inv-1" });
    responder = () => ok(saved);
    const { chip, onOptimistic, onBillPending, onSaved } = render({
      order: order({ invoice: "inv-1" }),
      openInvoice: { id: "inv-1", number: "OPEN-1" },
    });
    click(chip);
    await settle();
    expect(onOptimistic).not.toHaveBeenCalled();
    expect(calls[0].path).toBe(`/orders/${O1}/parcel/`);
    expect(calls[0].body).toEqual({ is_parcel: false });
    expect(calls[0].headers["Idempotency-Key"]).toBeTruthy();
    expect(onBillPending.mock.calls).toEqual([[true], [false]]);
    expect(onSaved).toHaveBeenCalledWith({ kind: "saved", order: saved, isParcel: false, invoiceId: "inv-1" });
  });

  it("open bill offline: explains up front, stays focusable and never queues", async () => {
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    const { chip, onOptimistic, onSaved } = render({ openInvoice: { id: "inv-1", number: "OPEN-1" } });
    await flush();
    expect(chip.disabled).toBe(false);
    expect(chip.getAttribute("aria-disabled")).toBe("true");
    const hint = document.querySelector(".parcel-toggle__msg");
    expect(hint?.textContent).toBe(PARCEL_OPEN_BILL_OFFLINE_MESSAGE);
    expect(chip.getAttribute("aria-describedby")).toBe(hint?.id);
    click(chip);
    await settle();
    expect(calls).toHaveLength(0);
    expect(onOptimistic).not.toHaveBeenCalled();
    expect(onSaved).not.toHaveBeenCalled();
    expect(await listOutboxJobs()).toHaveLength(0);
    expect(document.querySelector('.parcel-toggle__msg[role="alert"]')?.textContent).toBe(
      PARCEL_OPEN_BILL_OFFLINE_MESSAGE,
    );
  });

  it("an offline bill estimate waiting to sync blocks the change while online", async () => {
    const { chip } = render({ openInvoice: { id: "local-uuid", number: "OFFLINE" } });
    await flush();
    expect(document.querySelector(".parcel-toggle__msg")?.textContent).toBe(PARCEL_BILL_SYNC_MESSAGE);
    click(chip);
    await settle();
    expect(calls).toHaveLength(0);
  });

  it("disabled while the ticket is busy", async () => {
    const { chip, onOptimistic } = render({ disabled: true });
    expect(chip.disabled).toBe(true);
    click(chip);
    await settle();
    expect(onOptimistic).not.toHaveBeenCalled();
  });
});
