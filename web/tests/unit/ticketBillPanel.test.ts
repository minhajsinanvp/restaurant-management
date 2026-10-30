// Table bill panel (docs/v2/types/quick-bill.md § Table bill panel): preview rows and the slip.
import { createElement } from "react";
import { act } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TicketReceipt, lineStatusText } from "@/components/pos/TicketReceipt";
import { billPreviewKey, billPreviewRows, type BillPreview } from "@/lib/pos/billPreview";
import type { OrderLine } from "@/lib/pos/types";

import { mount, type Mounted } from "./renderHelpers";

const money = (v: string | number | null | undefined) => `₹${Number(v ?? 0).toFixed(2)}`;

function line(id: string, over: Partial<OrderLine> = {}): OrderLine {
  return {
    id,
    name_snapshot: `Dish ${id}`,
    quantity: "1",
    unit_price: "100.00",
    status: "pending",
    invoice: null,
    ...over,
  };
}

const preview: BillPreview = {
  subtotal: "690.00",
  line_discount_amount: "40.00",
  no_charge_amount: "0.00",
  packing_charge_amount: "0.00",
  service_charge_amount: "0.00",
  tax_amount: "32.50",
  round_off: "-0.50",
  total: "682.00",
  currency_code: "INR",
};

describe("billPreviewRows", () => {
  it("lists the sub total, then only the rows with money, in bill order", () => {
    expect(billPreviewRows(preview, "GST")).toEqual([
      { key: "subtotal", label: "Subtotal", amount: "690.00", sign: "" },
      { key: "items", label: "Item discounts", amount: "40.00", sign: "−" },
      { key: "tax", label: "GST", amount: "32.50", sign: "+" },
      { key: "round", label: "Round off", amount: "0.50", sign: "−" },
    ]);
  });

  it("GST already in the prices adds nothing", () => {
    const rows = billPreviewRows({ ...preview, line_discount_amount: undefined, round_off: "0.00" }, "GST (included)");
    expect(rows.map((r) => [r.label, r.sign])).toEqual([
      ["Subtotal", ""],
      ["GST (included)", ""],
    ]);
  });
});

describe("billPreviewKey", () => {
  it("changes with the unbilled lines and parcel, not with kitchen status", () => {
    const a = [line("1"), line("2", { quantity: "2" })];
    const key = billPreviewKey(a, false);
    expect(billPreviewKey([line("1", { status: "preparing" }), line("2", { quantity: "2", status: "served" })], false)).toBe(key);
    expect(billPreviewKey([line("1"), line("2", { quantity: "3" })], false)).not.toBe(key);
    expect(billPreviewKey(a, true)).not.toBe(key);
    // A voided or billed line leaves the preview.
    expect(billPreviewKey([...a, line("3", { status: "void" }), line("4", { invoice: "inv" })], false)).toBe(key);
  });
});

describe("lineStatusText", () => {
  it("says what the kitchen knows; void always shows", () => {
    expect(lineStatusText({ status: "pending" }, true)).toBe("New · not sent");
    expect(lineStatusText({ status: "preparing" }, true)).toBe("In kitchen");
    expect(lineStatusText({ status: "preparing" }, false)).toBe("");
    expect(lineStatusText({ status: "void", void_reason: "Wrong item" }, false)).toBe("Void · Wrong item");
  });
});

describe("TicketReceipt", () => {
  let mounted: Mounted | null = null;
  afterEach(() => {
    mounted?.unmount();
    mounted = null;
  });

  function render(props: Partial<Parameters<typeof TicketReceipt>[0]> = {}) {
    return mount(TicketReceipt, {
      shopName: "Big Day Cafe",
      meta: ["Table T4", "Eat here", "ORD-0091"],
      lines: [line("a", { quantity: "2", status: "preparing" }), line("b")],
      money,
      showStatus: true,
      emptyText: "No items yet",
      expandedId: null,
      onExpand: vi.fn(),
      renderActions: () => createElement("span", { className: "row-actions" }, "actions"),
      totals: createElement("p", { className: "slip-total" }, "Total ₹300.00"),
      ...props,
    });
  }

  it("draws the slip: shop, meta row, one row per line with qty, amount and kitchen status", () => {
    mounted = render();
    const c = mounted.container;
    expect(c.querySelector(".qr-shop")?.textContent).toBe("Big Day Cafe");
    expect([...c.querySelectorAll(".qr-meta span")].map((s) => s.textContent)).toEqual(["Table T4", "Eat here", "ORD-0091"]);
    const rows = [...c.querySelectorAll("li.tb-line")];
    expect(rows).toHaveLength(2);
    expect(rows[0].querySelector(".qr-line__qty")?.textContent).toBe("×2");
    expect(rows[0].querySelector(".qr-line__amt")?.textContent).toBe("₹200.00");
    expect(rows[0].textContent).toContain("In kitchen");
    expect(rows[1].classList.contains("is-new")).toBe(true);
    expect(rows[1].textContent).toContain("New · not sent");
    expect(c.querySelector(".slip-total")?.textContent).toBe("Total ₹300.00");
    expect(c.querySelector(".row-actions")).toBeNull();
  });

  it("Item / Qty / Rate / Amount heading like the printed bill; each row shows its rate", () => {
    mounted = render({ lines: [line("a", { quantity: "2", unit_price: "1240.50", status: "preparing" })] });
    const c = mounted.container;
    const head = c.querySelector(".qr-head");
    expect(head?.getAttribute("aria-hidden")).toBe("true");
    expect([...(head?.children ?? [])].map((s) => s.textContent)).toEqual(["Item", "Qty", "Rate", "Amount"]);
    const row = c.querySelector("li.tb-line");
    expect(row?.querySelector(".qr-line__qty")?.textContent).toBe("×2");
    expect(row?.querySelector(".qr-line__rate")?.textContent).toBe("at 1,240.50"); // "at " for screen readers
    expect(row?.querySelector(".qr-line__amt")?.textContent).toBe("₹2481.00");
    mounted.unmount();
    mounted = render({ lines: [] });
    expect(mounted.container.querySelector(".qr-head")).toBeNull();
  });

  it("a tap opens the row's controls; the open row shows them", () => {
    const onExpand = vi.fn();
    mounted = render({ onExpand });
    act(() => {
      mounted!.container.querySelector<HTMLButtonElement>("li.tb-line .tb-line__main")!.click();
    });
    expect(onExpand).toHaveBeenCalledWith("a");
    mounted.unmount();
    mounted = render({ expandedId: "b" });
    const open = mounted.container.querySelectorAll("li.tb-line")[1];
    expect(open.classList.contains("is-open")).toBe(true);
    expect(open.querySelector(".row-actions")).not.toBeNull();
  });

  it("select mode: tick boxes on the billable rows only", () => {
    const onToggle = vi.fn();
    mounted = render({
      lines: [line("a"), line("b", { invoice: "inv1" })],
      selectMode: true,
      isSelectable: (l) => !l.invoice,
      selectedIds: new Set(["a"]),
      onToggle,
    });
    const boxes = mounted.container.querySelectorAll<HTMLInputElement>("input[type=checkbox]");
    expect(boxes).toHaveLength(1);
    expect(boxes[0].checked).toBe(true);
    act(() => boxes[0].click());
    expect(onToggle).toHaveBeenCalledWith("a");
  });

  it("stamps the slip: red PRINTED · NOT PAID, green PAID", () => {
    mounted = render({ stamp: { title: "Printed", sub: "Not paid", tone: "printed" } });
    const stamp = mounted.container.querySelector(".qr-stamp");
    expect(stamp?.textContent).toBe("PrintedNot paid");
    expect(stamp?.classList.contains("is-paid")).toBe(false);
    expect(mounted.container.querySelector(".qr-paper")?.classList.contains("is-printed")).toBe(true);
    mounted.unmount();
    mounted = render({ stamp: { title: "Paid", sub: "CASH", tone: "paid" } });
    expect(mounted.container.querySelector(".qr-stamp.is-paid")?.textContent).toBe("PaidCASH");
    mounted.unmount();
    mounted = render();
    expect(mounted.container.querySelector(".qr-stamp")).toBeNull();
  });

  it("no lines: the empty text, no totals", () => {
    mounted = render({ lines: [] });
    expect(mounted.container.querySelector(".qr-empty")?.textContent).toBe("No items yet");
    expect(mounted.container.querySelector(".slip-total")).toBeNull();
  });
});
