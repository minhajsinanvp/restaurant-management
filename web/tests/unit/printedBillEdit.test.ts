// Edit items on a printed bill, Counter and ticket (docs/v2/types/quick-bill.md § Edit items on
// a printed bill): no band above the bill — the bill opens Edit items itself, the ticket's printed
// bill looks like Counter's, and both screens share the edit target.
import { act } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { BillSummary } from "@/components/pos/BillSummary";
import { QuickReceipt } from "@/components/pos/QuickReceipt";
import { TicketReceipt } from "@/components/pos/TicketReceipt";
import { billPicture, editTargetFrom, type EditInvoice } from "@/lib/pos/billEdit";
import type { QuickCartLine } from "@/lib/pos/quickBill";
import type { Invoice, OrderLine } from "@/lib/pos/types";

import { click, mount, type Mounted } from "./renderHelpers";

const money = (v: string | number | null | undefined) => `₹${Number(v ?? 0).toFixed(2)}`;

function orderLine(id: string, over: Partial<OrderLine> = {}): OrderLine {
  return {
    id,
    name_snapshot: `Dish ${id}`,
    quantity: "1",
    unit_price: "100.00",
    status: "preparing",
    invoice: null,
    ...over,
  };
}

const cartLine: QuickCartLine = {
  key: "c1",
  menu_item_id: "m1",
  variant_id: null,
  name: "Tender coconut",
  modifier_names: [],
  modifier_option_ids: [],
  kitchen_note: "",
  unit_price: "50.00",
  qty: 1,
  tax_rate: "5.00",
  packing_unit: "0.00",
};

let mounted: Mounted | null = null;
afterEach(() => {
  mounted?.unmount();
  mounted = null;
});

describe("QuickReceipt: the printed bill opens Edit items", () => {
  function render(props: Partial<Parameters<typeof QuickReceipt>[0]> = {}) {
    return mount(QuickReceipt, {
      shopName: "Demo Cafe",
      meta: ["Token 6", "Eat here", "6:01 pm"],
      lines: [cartLine],
      totals: { packing: "0.00", tax: "2.50", round_off: "0.50" },
      totalText: "₹53.00",
      taxLabel: "GST",
      showTax: true,
      money,
      printed: true,
      ...props,
    });
  }

  it("has its own Edit items button, and a tap anywhere on the bill opens it", () => {
    const onOpen = vi.fn();
    mounted = render({ onOpen });
    const paper = mounted.container.querySelector(".qr-paper")!;
    expect(paper.classList.contains("is-openable")).toBe(true);
    const button = mounted.container.querySelector<HTMLButtonElement>("button.qr-open")!;
    expect(button.textContent).toBe("Edit items");
    click(button);
    expect(onOpen).toHaveBeenCalledTimes(1);
    click(mounted.container.querySelector(".qr-line__name")!);
    expect(onOpen).toHaveBeenCalledTimes(2);
  });

  it("busy: neither the button nor a tap opens it; without onOpen there is no button", () => {
    const onOpen = vi.fn();
    mounted = render({ onOpen, busy: true });
    expect(mounted.container.querySelector<HTMLButtonElement>("button.qr-open")!.disabled).toBe(true);
    click(mounted.container.querySelector(".qr-line__name")!);
    expect(onOpen).not.toHaveBeenCalled();
    mounted.unmount();
    mounted = render();
    expect(mounted.container.querySelector("button.qr-open")).toBeNull();
    expect(mounted.container.querySelector(".qr-paper")!.classList.contains("is-openable")).toBe(false);
  });

  it("Edit items: the slip's top line says Editing with Cancel, instead of the shop name", () => {
    const onCancel = vi.fn();
    mounted = render({
      printed: false,
      editHead: { onCancel },
      fixedLines: [{ ...cartLine, key: "bill:1" }],
      fixedEdit: { kept: { "bill:1": 1 }, onStep: vi.fn(), onAll: vi.fn() },
      lines: [],
    });
    const head = mounted.container.querySelector(".qr-edit-head")!;
    expect(head.textContent).toContain("Editing");
    expect(mounted.container.querySelector(".qr-shop")).toBeNull();
    click(head.querySelector("button.qr-edit-head__cancel")!);
    expect(onCancel).toHaveBeenCalledTimes(1);
  });
});

describe("TicketReceipt: an open bill looks like Counter's and opens Edit items", () => {
  function render(props: Partial<Parameters<typeof TicketReceipt>[0]> = {}) {
    return mount(TicketReceipt, {
      shopName: "Demo Cafe",
      meta: ["Table T2", "Eat here", "ORD-0123"],
      lines: [orderLine("a", { invoice: "inv1" }), orderLine("b", { status: "pending" })],
      money,
      showStatus: true,
      emptyText: "No items yet",
      expandedId: null,
      onExpand: vi.fn(),
      renderActions: () => null,
      totals: null,
      ...props,
    });
  }

  it("rows on the open bill drop 'In kitchen · On bill'; a new row keeps 'New · not sent'", () => {
    mounted = render({ billOpen: true });
    const rows = [...mounted.container.querySelectorAll("li.tb-line")];
    expect(rows[0].textContent).not.toContain("On bill");
    expect(rows[0].textContent).not.toContain("In kitchen");
    expect(rows[1].textContent).toContain("New · not sent");
    mounted.unmount();
    // No open bill (a paid one, or none): as before.
    mounted = render();
    expect(mounted.container.querySelector("li.tb-line")!.textContent).toContain("In kitchen · On bill");
  });

  it("with onOpen: the Edit items button and a tap on a row on the bill open Edit items; a row not on it still opens its controls", () => {
    const onOpen = vi.fn();
    const onExpand = vi.fn();
    mounted = render({ billOpen: true, onOpen, onExpand });
    click(mounted.container.querySelector("button.qr-open")!);
    expect(onOpen).toHaveBeenCalledTimes(1);
    const mains = mounted.container.querySelectorAll<HTMLButtonElement>(".tb-line__main");
    act(() => mains[0].click());
    expect(onOpen).toHaveBeenCalledTimes(2);
    expect(onExpand).not.toHaveBeenCalled();
    act(() => mains[1].click());
    expect(onExpand).toHaveBeenCalledWith("b");
    expect(onOpen).toHaveBeenCalledTimes(2);
  });
});

describe("BillSummary compact (the open bill on the ticket)", () => {
  const invoice = {
    id: "inv1",
    number: "OPEN-1",
    status: "open",
    currency_code: "INR",
    subtotal: "40.00",
    tax_amount: "2.00",
    cgst_amount: "1.00",
    sgst_amount: "1.00",
    round_off: "0.00",
    total: "42.00",
    amount_paid: "0.00",
    amount_due: "42.00",
  } as unknown as Invoice;

  function rows(m: Mounted) {
    return [...m.container.querySelectorAll(".qr-totals > div")].map((d) => [
      d.querySelector("dt")?.textContent,
      d.querySelector("dd")?.textContent,
    ]);
  }

  it("one GST row and Total — no Sub total, CGST / SGST, Paid ₹0 or Due rows", () => {
    mounted = mount(BillSummary, { invoice, amountPaid: 0, amountDue: 42, compact: true });
    expect(rows(mounted)).toEqual([
      ["GST", "₹2.00"],
      ["Total", "₹42.00"],
    ]);
  });

  it("something paid: Paid and Due follow the Total", () => {
    mounted = mount(BillSummary, { invoice, amountPaid: 20, amountDue: 22, compact: true });
    expect(rows(mounted).slice(-2)).toEqual([
      ["Paid", "₹20.00"],
      ["Due", "₹22.00"],
    ]);
  });
});

describe("editTargetFrom", () => {
  it("takes the bill's rows, total and switches for the estimate", () => {
    const inv = {
      id: "inv1",
      status: "open",
      number: "OPEN-1",
      total: "95.00",
      currency_code: "INR",
      document_type: "tax_invoice",
      packing_applied: false,
      prices_include_tax: false,
      discount_type: "none",
      discount_value: "0",
      lines: [
        { id: "l1", menu_item: "m1", variant: null, name_snapshot: "Lime soda", quantity: "2", unit_price: "40.00", tax_rate: "5.00" },
      ],
    } as unknown as EditInvoice;
    const t = editTargetFrom(inv, { orderId: "o1", token: "Table T2", title: "Table T2", takeaway: false, currency: "INR" });
    expect(t).toMatchObject({ invoiceId: "inv1", orderId: "o1", token: "Table T2", total: "95.00", billOfSupply: false, discount: null });
    expect(t.lines).toHaveLength(1);
    expect(t.lines[0]).toMatchObject({ key: "bill:l1", invoiceLineId: "l1", name: "Lime soda", qty: 2 });
  });
});

describe("billPicture (a bill picked from Unpaid bills, drawn on Counter's panel)", () => {
  const INR = { currency_code: "INR", tax_regime: "regular" };
  function target(total: string) {
    const inv = {
      id: "inv1",
      status: "open",
      number: "OPEN-1",
      total,
      currency_code: "INR",
      document_type: "tax_invoice",
      packing_applied: false,
      prices_include_tax: false,
      lines: [
        { id: "l1", menu_item: "m1", variant: null, name_snapshot: "Lime soda", quantity: "2", unit_price: "40.00", tax_rate: "5.00" },
      ],
    } as unknown as EditInvoice;
    return editTargetFrom(inv, { orderId: "o1", token: "Token 6", title: "Token 6 · Counter", takeaway: false, currency: "INR" });
  }

  it("the device's totals for the bill's rows; exact when they come to the bill's total", () => {
    const p = billPicture(target("84.00"), INR, undefined);
    expect(p.totals).toMatchObject({ subtotal: "80.00", tax: "4.00", total: "84.00" });
    expect(p.exact).toBe(true);
  });

  it("a bill the device can't work out (service charge …) is not exact: the slip shows the total only", () => {
    expect(billPicture(target("95.00"), INR, undefined).exact).toBe(false);
  });
});

describe("QuickReceipt (Counter): Item / Qty / Amount, the rate as a grey line under the name", () => {
  const props = {
    shopName: "Demo Cafe",
    meta: ["Token 6", "Eat here", "6:01 pm"] as [string, string, string],
    totals: { packing: "0.00", tax: "5.00", round_off: "0.00" },
    totalText: "₹105.00",
    taxLabel: "GST",
    showTax: true,
    money,
  };
  const texts = (sel: string) => [...(mounted?.container.querySelectorAll(sel) ?? [])].map((el) => el.textContent);

  it("no Rate column (− qty + leave no room): '@ rate' under every name, qty 1 too", () => {
    mounted = mount(QuickReceipt, {
      ...props,
      lines: [{ ...cartLine, qty: 2 }, { ...cartLine, key: "c2", name: "Puffs", unit_price: "1240.50" }],
      fixedLines: [{ ...cartLine, key: "f1", name: "Lime soda", unit_price: "40.00" }],
      onQty: vi.fn(),
    });
    expect(texts(".qr-head span")).toEqual(["Item", "Qty", "Amount"]);
    expect(mounted.container.querySelector(".qr-line__rate")).toBeNull();
    expect(texts(".qr-line__at")).toEqual(["@ 40.00", "@ 50.00", "@ 1,240.50"]);
    const slip = mounted.container.querySelector(".qr-slip");
    expect(slip?.classList.contains("qr-slip--no-rate")).toBe(true);
    expect(slip?.classList.contains("has-steps")).toBe(true);
  });

  it("a printed bill (no − qty +): same heading and '@ rate' lines", () => {
    mounted = mount(QuickReceipt, { ...props, lines: [{ ...cartLine, qty: 3 }], printed: true });
    expect(texts(".qr-head span")).toEqual(["Item", "Qty", "Amount"]);
    expect(texts(".qr-line__at")).toEqual(["@ 50.00"]);
    expect(mounted.container.querySelector(".qr-slip")?.classList.contains("has-steps")).toBe(false);
  });

  it("Edit items: no heading; new rows still show '@ rate'", () => {
    mounted = mount(QuickReceipt, {
      ...props,
      lines: [{ ...cartLine, key: "n1", qty: 2 }],
      fixedLines: [cartLine],
      fixedEdit: { kept: {}, onStep: vi.fn(), onAll: vi.fn() },
      onQty: vi.fn(),
    });
    expect(mounted.container.querySelector(".qr-head")).toBeNull();
    expect(texts(".qr-lines--new .qr-line__at")).toEqual(["@ 50.00"]);
  });

  it("no rows: no heading", () => {
    mounted = mount(QuickReceipt, { ...props, lines: [], emptyText: "Tap an item" });
    expect(mounted.container.querySelector(".qr-head")).toBeNull();
  });
});

describe("QuickReceipt: a part-paid bill", () => {
  it("shows Paid and Due under the Total", () => {
    mounted = mount(QuickReceipt, {
      shopName: "Demo Cafe",
      meta: ["Token 6", "Eat here", "4:37 pm · 6 h 22 min"],
      lines: [cartLine],
      totals: { packing: "0.00", tax: "2.50", round_off: "0.50" },
      totalText: "₹53.00",
      taxLabel: "GST",
      showTax: true,
      paidDue: { paid: "₹20.00", due: "₹33.00" },
      money,
      printed: true,
    });
    const rows = Array.from(mounted.container.querySelectorAll(".qr-totals > div")).map((d) => d.textContent);
    expect(rows.slice(-3)).toEqual(["Total₹53.00", "Paid₹20.00", "Due₹33.00"]);
  });
});
