import { afterEach, describe, expect, it, vi } from "vitest";

import { AddItemSheet, SINGLE_QTY_KEY } from "@/components/pos/AddItemSheet";
import { KdsTicket } from "@/components/kds/KdsTicket";
import type { Order } from "@/lib/kds/types";
import type { MenuItem } from "@/lib/pos/types";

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

const plainItem = {
  id: "m1",
  name: "Chicken Biryani",
  base_price: "220.00",
  variants: [],
  category_name: "Mains",
} as unknown as MenuItem;

describe("AddItemSheet (keyboard)", () => {
  it("starts on Add, number keys set qty, +/- adjust, Enter adds, Esc cancels", () => {
    const onSetQty = vi.fn();
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    mounted = mount(AddItemSheet, {
      item: plainItem,
      qtys: { [SINGLE_QTY_KEY]: 2 },
      busy: false,
      money: (v: string | number | null | undefined) => String(v),
      onSetQty,
      onConfirm,
      onCancel,
    });
    expect(document.activeElement?.textContent).toContain("Add 2×");
    key(document.activeElement as HTMLElement, "4");
    expect(onSetQty).toHaveBeenLastCalledWith(SINGLE_QTY_KEY, 4);
    key(document.activeElement as HTMLElement, "+");
    expect(onSetQty).toHaveBeenLastCalledWith(SINGLE_QTY_KEY, 3);
    key(document.activeElement as HTMLElement, "-");
    expect(onSetQty).toHaveBeenLastCalledWith(SINGLE_QTY_KEY, 1);
    const dialog = document.querySelector('[role="dialog"]') as HTMLElement;
    dialog.focus();
    key(dialog, "Enter");
    expect(onConfirm).toHaveBeenCalledTimes(1);
    key(dialog, "Escape");
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it("quantity chips expose pressed state and are real buttons", () => {
    mounted = mount(AddItemSheet, {
      item: plainItem,
      qtys: { [SINGLE_QTY_KEY]: 3 },
      busy: false,
      money: (v: string | number | null | undefined) => String(v),
      onSetQty: vi.fn(),
      onConfirm: vi.fn(),
      onCancel: vi.fn(),
    });
    const pressed = document.querySelector('.qty-chip[aria-pressed="true"]');
    expect(pressed?.textContent).toBe("3");
  });
});

const ticket: Order = {
  id: "o1",
  number: "ORD-0007",
  status: "in_kitchen",
  table_label: "T3",
  created_at: "2026-10-17T10:00:00Z",
  lines: [
    { id: "l1", name_snapshot: "Dosa", quantity: "2", status: "preparing", kitchen_note: "" },
    { id: "l2", name_snapshot: "Tea", quantity: "1", status: "ready", kitchen_note: "" },
    { id: "l3", name_snapshot: "Vada", quantity: "1", status: "pending", kitchen_note: "" },
  ],
};

function renderTicket(canRecall: boolean) {
  const onBump = vi.fn();
  const onRecall = vi.fn();
  mounted = mount(KdsTicket, {
    order: ticket,
    lines: ticket.lines,
    isNew: false,
    isAddon: (l: Order["lines"][number]) => l.id === "l2",
    busyLine: null,
    disabled: false,
    canRecall,
    bumpLabel: (s: string) => (s === "preparing" ? "Mark ready" : "Mark served"),
    onBump,
    onRecall,
  });
  return { onBump, onRecall };
}

describe("KdsTicket (forward-only)", () => {
  it("kitchen staff only get forward bumps; unfired lines have none", () => {
    const { onBump } = renderTicket(false);
    const labels = [...document.querySelectorAll("button")].map((b) => b.textContent);
    expect(labels).toEqual(["Mark ready", "Mark served"]);
    expect(document.body.textContent).toContain("not fired");
    expect(document.querySelector(".is-addon .kds-badge")?.textContent).toBe("Add-on");
    click(document.querySelector("button") as HTMLButtonElement);
    expect(onBump).toHaveBeenCalledWith(expect.objectContaining({ id: "l1" }));
  });

  it("managers also get a one-step Recall on ready lines", () => {
    const { onRecall } = renderTicket(true);
    const recall = [...document.querySelectorAll("button")].find((b) => b.textContent === "Recall");
    expect(recall).toBeTruthy();
    click(recall as HTMLButtonElement);
    expect(onRecall).toHaveBeenCalledWith(expect.objectContaining({ id: "l2" }));
  });
});
