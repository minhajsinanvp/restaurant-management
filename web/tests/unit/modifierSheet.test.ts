import { act } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AddItemSheet, SINGLE_QTY_KEY } from "@/components/pos/AddItemSheet";
import { ReceiptView } from "@/components/pos/ReceiptView";
import { TicketLineRow } from "@/components/pos/TicketLineRow";
import { KdsTicket } from "@/components/kds/KdsTicket";
import type { Order as KdsOrder } from "@/lib/kds/types";
import { formatCurrency } from "@/lib/money";
import type { MenuItem, Order } from "@/lib/pos/types";
import type { Receipt } from "@/lib/receipt";

import { click, key, mount, type Mounted } from "./renderHelpers";

Object.defineProperty(HTMLElement.prototype, "getClientRects", {
  configurable: true,
  value() {
    return [{ width: 1, height: 1 }];
  },
});

let mounted: Mounted | null = null;
afterEach(() => {
  mounted?.unmount();
  mounted = null;
  document.body.innerHTML = "";
});

const money = (v: string | number | null | undefined) => formatCurrency(v, "INR");

const dosa = {
  id: "m1",
  name: "Masala Dosa",
  base_price: "120.00",
  currency_code: "INR",
  is_veg: true,
  category_name: "Breakfast",
  variants: [],
  modifier_groups: [
    {
      id: "g-spice",
      name: "Spice level",
      min_select: 1,
      max_select: 1,
      options: [
        { id: "o-mild", name: "Mild spice", price: "0.00" },
        { id: "o-hot", name: "Extra spicy", price: "0.00" },
      ],
    },
    {
      id: "g-addons",
      name: "Add-ons",
      min_select: 0,
      max_select: 2,
      options: [
        { id: "o-cheese", name: "Extra cheese", price: "20.00" },
        { id: "o-egg", name: "Egg", price: "15.00" },
        { id: "o-chutney", name: "Extra chutney", price: "0.00" },
      ],
    },
    {
      id: "g-bread",
      name: "Side",
      min_select: 0,
      max_select: 1,
      options: [{ id: "o-vada", name: "Vada", price: "25.00" }],
    },
  ],
} satisfies MenuItem;

function renderSheet(item: MenuItem, qtys: Record<string, number> = { [SINGLE_QTY_KEY]: 1 }) {
  const onConfirm = vi.fn();
  const onSetQty = vi.fn();
  mounted = mount(AddItemSheet, {
    item,
    qtys,
    busy: false,
    money,
    onSetQty,
    onConfirm,
    onCancel: vi.fn(),
  });
  return { onConfirm, onSetQty };
}

const input = (value: string) =>
  document.querySelector<HTMLInputElement>(`input[value="${value}"]`) as HTMLInputElement;
const addButton = () => document.querySelector<HTMLButtonElement>("[data-dialog-primary]") as HTMLButtonElement;

describe("AddItemSheet with modifiers", () => {
  it("renders radio groups for single choice and checkboxes for multi, with semantics", () => {
    renderSheet(dosa);
    const fieldsets = [...document.querySelectorAll("fieldset.mod-group")];
    expect(fieldsets.map((f) => f.querySelector("legend")?.textContent)).toEqual([
      "Spice level Required · pick 1",
      "Add-ons Optional · up to 2",
      "Side Optional · pick 1",
    ]);
    expect(input("o-mild").type).toBe("radio");
    expect(input("o-cheese").type).toBe("checkbox");
    // Every chip is a labelled control; free options show no price, priced ones do.
    expect(input("o-mild").closest("label")?.textContent).toBe("Mild spice");
    expect(input("o-cheese").closest("label")?.textContent).toBe(`Extra cheese+${money("20.00")}`);
    // Optional single choice offers "None" (selected by default).
    const none = fieldsets[2].querySelector<HTMLInputElement>("input[type=radio]") as HTMLInputElement;
    expect(none.closest("label")?.textContent).toBe("None");
    expect(none.checked).toBe(true);
  });

  it("blocks Add until the required group is picked, with the reason, then sends ordered ids", () => {
    const { onConfirm } = renderSheet(dosa);
    // Initial focus goes to the first required group's first chip.
    expect(document.activeElement).toBe(input("o-mild"));
    expect(addButton().disabled).toBe(true);
    expect(document.querySelector(".add-sheet-reason")?.textContent).toBe("Choose Spice level");
    expect(addButton().getAttribute("aria-describedby")).toBe(
      document.querySelector(".add-sheet-reason")?.id,
    );

    // Enter on a chip while invalid does nothing.
    key(input("o-mild"), "Enter");
    expect(onConfirm).not.toHaveBeenCalled();

    click(input("o-egg"));
    click(input("o-cheese"));
    click(input("o-hot"));
    expect(addButton().disabled).toBe(false);
    expect(document.querySelector(".add-sheet-reason")).toBeNull();
    expect(document.querySelector(".add-sheet-preview")?.textContent).toBe(
      `${money("155.00")} × 1 (incl. ${money("35.00")} options)${money("155.00")}`,
    );

    // Enter on a chip adds once valid; ids follow group then option order, not tap order.
    key(input("o-hot"), "Enter");
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(onConfirm).toHaveBeenLastCalledWith(["o-hot", "o-cheese", "o-egg"], "");
  });

  it("disables the remaining multi chips at max and re-enables on untick", () => {
    renderSheet(dosa);
    click(input("o-cheese"));
    click(input("o-egg"));
    expect(input("o-chutney").disabled).toBe(true);
    click(input("o-egg"));
    expect(input("o-chutney").disabled).toBe(false);
  });

  it("number keys still set the quantity while a chip has focus", () => {
    const { onSetQty } = renderSheet(dosa);
    input("o-mild").focus();
    key(input("o-mild"), "3");
    expect(onSetQty).toHaveBeenLastCalledWith(SINGLE_QTY_KEY, 3);
    expect(input("o-mild").checked).toBe(false); // the key did not pick anything
  });

  it("previews qty × unit incl. options and clears an optional single choice with None", () => {
    renderSheet(dosa, { [SINGLE_QTY_KEY]: 2 });
    click(input("o-mild"));
    click(input("o-vada"));
    expect(document.querySelector(".add-sheet-preview strong")?.textContent).toBe(money("290.00"));
    const none = [...document.querySelectorAll<HTMLInputElement>("fieldset.mod-group")][2].querySelector(
      "input",
    ) as HTMLInputElement;
    click(none);
    expect(input("o-vada").checked).toBe(false);
    expect(document.querySelector(".add-sheet-preview strong")?.textContent).toBe(money("240.00"));
  });

  it("applies the options to every size of a multi-size item", () => {
    const biryani = {
      ...dosa,
      name: "Biryani",
      variants: [
        { id: "v-half", name: "Half", price: "150.00" },
        { id: "v-full", name: "Full", price: "250.00" },
      ],
    } satisfies MenuItem;
    const { onConfirm } = renderSheet(biryani, { "v-half": 1, "v-full": 2 });
    click(input("o-mild"));
    click(input("o-cheese"));
    // (150 + 20) × 1 + (250 + 20) × 2
    expect(document.querySelector(".add-sheet-preview strong")?.textContent).toBe(money("710.00"));
    expect(document.querySelector(".variant-qty-row strong")?.textContent).toContain(money("170.00"));
    click(addButton());
    expect(onConfirm).toHaveBeenLastCalledWith(["o-mild", "o-cheese"], "");
  });

  it("an item without modifier groups keeps the old sheet and adds with []", () => {
    const { onConfirm } = renderSheet({ ...dosa, modifier_groups: undefined });
    expect(document.querySelector(".mod-picker")).toBeNull();
    expect(document.querySelector(".add-sheet-preview")).toBeNull();
    expect(document.activeElement).toBe(addButton());
    const dialog = document.querySelector('[role="dialog"]') as HTMLElement;
    act(() => dialog.focus());
    key(dialog, "Enter");
    expect(onConfirm).toHaveBeenLastCalledWith([], "");
  });

  it("shows the API error inside the sheet", () => {
    mounted = mount(AddItemSheet, {
      item: dosa,
      qtys: { [SINGLE_QTY_KEY]: 1 },
      busy: false,
      money,
      error: "Choose Spice level (Ref: req-1)",
      onSetQty: vi.fn(),
      onConfirm: vi.fn(),
      onCancel: vi.fn(),
    });
    expect(document.querySelector('.add-sheet-error[role="alert"]')?.textContent).toBe(
      "Choose Spice level (Ref: req-1)",
    );
  });
});

describe("modifiers on lines", () => {
  it("ticket line lists modifiers under the name and labels controls with them", () => {
    const line: Order["lines"][number] = {
      id: "l1",
      name_snapshot: "Masala Dosa",
      quantity: "2",
      unit_price: "140.00",
      status: "pending",
      modifiers: [
        { option_id: "o-mild", group_id: "g", group_name: "Spice level", name: "Mild spice", price: "0.00" },
        { option_id: "o-cheese", group_id: "g2", group_name: "Add-ons", name: "Extra cheese", price: "20.00" },
      ],
    };
    const list = document.createElement("ul");
    document.body.appendChild(list);
    mounted = mount(TicketLineRow, {
      line,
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
    });
    const mods = [...document.querySelectorAll(".ticket-line-mod")].map((m) => m.textContent);
    expect(mods).toEqual(["+ Mild spice", "+ Extra cheese"]);
    expect(document.querySelector('[aria-label^="Void"]')?.getAttribute("aria-label")).toBe(
      "Void Masala Dosa + Mild spice + Extra cheese",
    );
    expect(document.querySelector(".ticket-line-price")?.textContent).toBe(money("280.00"));
  });

  it("KDS card shows one modifier per row from names or snapshots", () => {
    const order: KdsOrder = {
      id: "o1",
      number: "ORD-9",
      status: "in_kitchen",
      table_label: "T1",
      created_at: "2026-10-17T10:00:00Z",
      lines: [
        {
          id: "l1",
          name_snapshot: "Dosa",
          quantity: "1",
          status: "preparing",
          kitchen_note: "",
          modifiers: ["Extra spicy", "Egg"],
        },
        {
          id: "l2",
          name_snapshot: "Tea",
          quantity: "2",
          status: "preparing",
          kitchen_note: "",
          modifiers: [{ name: "Less sugar", price: "0.00" }],
        },
        { id: "l3", name_snapshot: "Vada", quantity: "1", status: "preparing", kitchen_note: "" },
      ],
    };
    mounted = mount(KdsTicket, {
      order,
      lines: order.lines,
      isNew: false,
      isAddon: () => false,
      busyLine: null,
      disabled: false,
      canRecall: false,
      bumpLabel: () => "Mark ready",
      onBump: vi.fn(),
      onRecall: vi.fn(),
    });
    const lists = [...document.querySelectorAll(".line .mods")];
    expect(lists).toHaveLength(2);
    expect([...lists[0].querySelectorAll("li")].map((li) => li.textContent)).toEqual(["+ Extra spicy", "+ Egg"]);
    expect(lists[1].textContent).toBe("+ Less sugar");
    expect(document.querySelector("button")?.getAttribute("aria-label")).toBe("Mark ready: 1× Dosa (Extra spicy, Egg)");
  });

  it("receipt prints indented + rows, price only when > 0, in the receipt currency", () => {
    const receipt = {
      currency_code: "USD",
      document_type: "tax_invoice",
      document_title: "TAX INVOICE",
      is_provisional: false,
      invoice_number: "MM/26-27/0001",
      status: "closed",
      is_duplicate: false,
      issued_at_local: "17/10/2026 07:45 PM",
      table_label: "T1",
      order_number: "ORD-1",
      supplier: { trade_name: "Demo Cafe", legal_name: "", branch_name: "", address_lines: [], state_name: "", state_code: "", phone: "", gstin: "" },
      buyer: null,
      place_of_supply: null,
      inter_state: false,
      lines: [
        {
          name: "Masala Dosa",
          hsn_sac_code: "996331",
          quantity: "1",
          unit_price: "140.00",
          amount: "140.00",
          taxable_value: "140.00",
          tax_rate: "5",
          line_total: "147.00",
          modifiers: [
            { name: "Mild spice", price: "0.00" },
            { name: "Extra cheese", price: "20.00" },
          ],
        },
        {
          name: "Tea",
          hsn_sac_code: "996331",
          quantity: "1",
          unit_price: "20.00",
          amount: "20.00",
          taxable_value: "20.00",
          tax_rate: "5",
          line_total: "21.00",
        },
      ],
      subtotal: "160.00",
      discount_amount: "0.00",
      discount_reason: "",
      service_charge: { applied: false, label: "", type: "none", value: "0", amount: "0.00" },
      taxable_value: "160.00",
      tax_summary: [],
      igst_total: "0.00",
      round_off: "0.00",
      total: "168.00",
      grand_total: "168.00",
      amount_in_words: "",
      amount_paid: "168.00",
      amount_due: "0.00",
      payments: [],
      fssai_line: "",
      legend: "",
      footer: "",
      upi_qr: null,
    } as unknown as Receipt;
    mounted = mount(ReceiptView, { receipt, paper: "80" });
    const rows = [...document.querySelectorAll(".rcpt-mod")].map((r) => r.textContent);
    expect(rows).toEqual(["+ Mild spice", `+ Extra cheese ${formatCurrency("20.00", "USD")}`]);
    expect(rows.join(" ")).not.toContain("₹");
  });
});
