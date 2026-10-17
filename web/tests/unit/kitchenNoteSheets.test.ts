// Kitchen notes UI (docs/v2/types/kitchen-notes.md § POS UI / Kitchen): add-item sheet
// section, edit-note sheet (real outbox on fake-indexeddb), ticket line and KDS card.
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AddItemSheet, SINGLE_QTY_KEY } from "@/components/pos/AddItemSheet";
import { KitchenNoteSheet, type KitchenNoteSaved } from "@/components/pos/KitchenNoteSheet";
import { TicketLineRow } from "@/components/pos/TicketLineRow";
import { KdsTicket } from "@/components/kds/KdsTicket";
import type { Order as KdsOrder } from "@/lib/kds/types";
import { formatCurrency } from "@/lib/money";
import { offlineDb } from "@/lib/pos/offline/db";
import { listOutboxJobs } from "@/lib/pos/offline/outbox";
import { setSession } from "@/lib/pos/session";
import type { KitchenNote, MenuItem, Order, OrderLine } from "@/lib/pos/types";

import { click, flush, key, mount, type Mounted } from "./renderHelpers";

Object.defineProperty(HTMLElement.prototype, "getClientRects", {
  configurable: true,
  value() {
    return [{ width: 1, height: 1 }];
  },
});

const money = (v: string | number | null | undefined) => formatCurrency(v, "INR");

const O1 = "11111111-1111-4111-8111-111111111111";
const L1 = "33333333-3333-4333-8333-333333333333";
const BEV = "c-bev";
const MAINS = "c-mains";

const PRESETS: KitchenNote[] = [
  { id: "n-less", text: "Less spicy", category_ids: [], sort_order: 0, is_active: true },
  { id: "n-onion", text: "No onion", category_ids: [], sort_order: 1, is_active: true },
  { id: "n-ice", text: "No ice", category_ids: [BEV], sort_order: 2, is_active: true },
];

const dosa: MenuItem = {
  id: "m1",
  name: "Masala Dosa",
  category: MAINS,
  category_name: "Mains",
  base_price: "120.00",
  currency_code: "INR",
  is_veg: true,
  variants: [],
};

type Call = { path: string; method: string; body: unknown; headers: Record<string, string> };
let calls: Call[] = [];
let responder: (c: Call) => Response = () => ok({});

function ok(data: unknown): Response {
  return new Response(JSON.stringify({ ok: true, data }), { status: 200, headers: { "Content-Type": "application/json" } });
}
function fail(status: number, code: string, message: string): Response {
  return new Response(JSON.stringify({ ok: false, error: { code, message }, meta: { request_id: "req-9" } }), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

let mounted: Mounted | null = null;

beforeEach(async () => {
  localStorage.clear();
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
  mounted?.unmount();
  mounted = null;
  document.body.innerHTML = "";
  localStorage.clear();
  vi.unstubAllGlobals();
});

function setInput(el: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
  act(() => {
    setter?.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

const chip = (text: string) =>
  [...document.querySelectorAll<HTMLButtonElement>(".kn-chip")].find((b) => b.textContent === text) as HTMLButtonElement;
const noteInput = () => document.querySelector<HTMLInputElement>(".kn-input") as HTMLInputElement;
const primary = () => document.querySelector<HTMLButtonElement>("[data-dialog-primary]") as HTMLButtonElement;

function renderAdd(item: MenuItem, kitchenNotes: KitchenNote[] | null | undefined = PRESETS) {
  const onConfirm = vi.fn();
  const onSetQty = vi.fn();
  mounted = mount(AddItemSheet, {
    item,
    qtys: { [SINGLE_QTY_KEY]: 1 },
    busy: false,
    money,
    kitchenNotes,
    onSetQty,
    onConfirm,
    onCancel: vi.fn(),
  });
  return { onConfirm, onSetQty };
}

describe("AddItemSheet kitchen note", () => {
  it("offers this item's presets as toggle chips and sends them in tap order with the free text", () => {
    const { onConfirm } = renderAdd(dosa);
    expect(document.querySelector("fieldset.kn-picker legend")?.textContent).toBe("Kitchen note Optional");
    // "No ice" is scoped to Beverages, so a dosa doesn't get it.
    expect([...document.querySelectorAll(".kn-chip")].map((b) => b.textContent)).toEqual(["Less spicy", "No onion"]);
    expect(chip("No onion").getAttribute("aria-pressed")).toBe("false");

    click(chip("No onion"));
    click(chip("Less spicy"));
    expect(chip("No onion").getAttribute("aria-pressed")).toBe("true");
    setInput(noteInput(), "  for   kid ");
    expect(document.querySelector(".kn-preview")?.textContent).toBe("> Kitchen gets: No onion, Less spicy · for kid");
    expect(document.querySelector(".kn-counter")?.textContent).toBe("Kitchen note length 30/80");
    expect(noteInput().getAttribute("aria-describedby")).toBe(document.querySelector(".kn-counter")?.id);

    click(primary());
    expect(onConfirm).toHaveBeenLastCalledWith([], "No onion, Less spicy · for kid");
  });

  it("number keys type into the note field; elsewhere they still set the quantity", () => {
    const { onSetQty } = renderAdd(dosa);
    act(() => noteInput().focus());
    key(noteInput(), "3");
    key(noteInput(), "+");
    expect(onSetQty).not.toHaveBeenCalled();
    key(chip("Less spicy"), "4");
    expect(onSetQty).toHaveBeenLastCalledWith(SINGLE_QTY_KEY, 4);
  });

  it("Enter in the note field adds the item", () => {
    const { onConfirm } = renderAdd(dosa);
    setInput(noteInput(), "well done");
    key(noteInput(), "Enter");
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(onConfirm).toHaveBeenLastCalledWith([], "well done");
  });

  it("blocks Add with a reason when chips + text pass 80 characters", () => {
    const { onConfirm } = renderAdd(dosa);
    click(chip("Less spicy"));
    setInput(noteInput(), "x".repeat(75));
    expect(primary().disabled).toBe(true);
    const reason = document.querySelector(".add-sheet-reason");
    expect(reason?.textContent).toBe("Kitchen note is too long (88/80)");
    expect(primary().getAttribute("aria-describedby")).toBe(reason?.id);
    expect(noteInput().getAttribute("aria-invalid")).toBe("true");
    key(noteInput(), "Enter");
    expect(onConfirm).not.toHaveBeenCalled();
    click(chip("Less spicy"));
    expect(primary().disabled).toBe(false);
  });

  it("free text only when the shop has no presets; no section at all on an older API", () => {
    renderAdd(dosa, []);
    expect(document.querySelector(".kn-picker")).not.toBeNull();
    expect(document.querySelector(".kn-chips")).toBeNull();
    mounted?.unmount();
    const { onConfirm } = renderAdd(dosa, null);
    expect(document.querySelector(".kn-picker")).toBeNull();
    click(primary());
    expect(onConfirm).toHaveBeenLastCalledWith([], "");
  });
});

function pendingLine(extra: Partial<OrderLine> = {}): OrderLine {
  return {
    id: L1,
    menu_item: "m1",
    name_snapshot: "Masala Dosa",
    quantity: "2",
    unit_price: "120.00",
    status: "pending",
    kitchen_note: "No onion · for kid",
    ...extra,
  };
}

function orderWith(line: OrderLine): Order {
  return { id: O1, number: "ORD-1", status: "open", table: null, table_label: "Takeaway", invoice: null, lines: [line] };
}

function renderNoteSheet(line = pendingLine()) {
  const onDone = vi.fn<(saved: KitchenNoteSaved) => void>();
  const onClose = vi.fn();
  mounted = mount(KitchenNoteSheet, {
    line,
    orderId: O1,
    kitchenNotes: PRESETS,
    menuItem: dosa,
    onClose,
    onDone,
  });
  return { onDone, onClose };
}

async function settle() {
  for (let i = 0; i < 8; i += 1) await flush();
}

describe("KitchenNoteSheet", () => {
  beforeEach(() => {
    setSession("democafe", "tok-a", { id: "user-a", email: "a@democafe.test", role: "cashier" });
  });

  it("prefills chips + free text from the line and saves through the note endpoint", async () => {
    const saved = orderWith(pendingLine({ kitchen_note: "No onion, Less spicy · for kid" }));
    responder = () => ok(saved);
    const { onDone } = renderNoteSheet();
    expect(chip("No onion").getAttribute("aria-pressed")).toBe("true");
    expect(chip("Less spicy").getAttribute("aria-pressed")).toBe("false");
    expect(noteInput().value).toBe("for kid");
    // Nothing changed yet → Save disabled with a hint.
    expect(primary().disabled).toBe(true);
    expect(document.querySelector(".kn-sheet__hint")?.textContent).toBe("No change yet.");

    click(chip("Less spicy"));
    expect(primary().disabled).toBe(false);
    key(noteInput(), "Enter");
    await settle();

    expect(calls).toHaveLength(1);
    expect(calls[0].path).toBe(`/orders/lines/${L1}/note/`);
    expect(calls[0].method).toBe("POST");
    expect(calls[0].body).toMatchObject({ kitchen_note: "No onion, Less spicy · for kid" });
    expect(calls[0].headers["Idempotency-Key"]).toBeTruthy();
    expect(onDone).toHaveBeenCalledWith({
      kind: "saved",
      order: saved,
      message: "Note on Masala Dosa: No onion, Less spicy · for kid",
    });
  });

  it("queues the edit offline (kind order.line_note, scoped to the order)", async () => {
    responder = () => {
      throw new TypeError("Failed to fetch");
    };
    const { onDone } = renderNoteSheet();
    setInput(noteInput(), "");
    expect(primary().textContent).toBe("Save note");
    click(chip("No onion")); // untick the only chip → note becomes empty
    expect(primary().textContent).toBe("Remove note");
    click(primary());
    await settle();

    const [job] = await listOutboxJobs();
    expect(job).toMatchObject({
      kind: "order.line_note",
      path: `/orders/lines/${L1}/note/`,
      scope: [O1],
      body: { kitchen_note: "" },
    });
    expect(onDone).toHaveBeenCalledWith(
      expect.objectContaining({ kind: "queued", lineId: L1, kitchenNote: "" }),
    );
  });

  it("keeps a server refusal inside the sheet with the request id", async () => {
    responder = () => fail(400, "order_error", "Already sent to the kitchen — tell the kitchen or void and re-add.");
    const { onDone } = renderNoteSheet();
    setInput(noteInput(), "extra crisp");
    click(primary());
    await settle();
    expect(onDone).not.toHaveBeenCalled();
    expect(document.querySelector('.add-sheet-error[role="alert"]')?.textContent).toBe(
      "Already sent to the kitchen — tell the kitchen or void and re-add. (Ref: req-9)",
    );
    expect(await listOutboxJobs()).toHaveLength(0);
  });
});

describe("kitchen note on lines", () => {
  function renderRow(line: OrderLine, canEditNote: boolean) {
    const onEditNote = vi.fn();
    mounted = mount(TicketLineRow, {
      line,
      selectable: true,
      selected: false,
      selectDisabled: false,
      canChangeQty: true,
      canVoid: true,
      canEditNote,
      busy: false,
      money,
      onToggle: vi.fn(),
      onQty: vi.fn(),
      onVoid: vi.fn(),
      onEditNote,
    });
    return { onEditNote };
  }

  it("ticket line shows the note under the name; pending lines get an edit action", () => {
    const { onEditNote } = renderRow(pendingLine({ kitchen_note: "Less spicy, No onion" }), true);
    expect(document.querySelector(".ticket-line-note")?.textContent).toBe("> Kitchen note: Less spicy, No onion");
    const edit = document.querySelector<HTMLButtonElement>(".btn-line-note") as HTMLButtonElement;
    expect(edit.getAttribute("aria-label")).toBe("Edit kitchen note for Masala Dosa");
    expect(edit.classList.contains("is-set")).toBe(true);
    click(edit);
    expect(onEditNote).toHaveBeenCalledTimes(1);
  });

  it("fired lines show the note read-only; no note → nothing rendered", () => {
    renderRow(pendingLine({ status: "preparing", kitchen_note: "Parcel" }), false);
    expect(document.querySelector(".ticket-line-note")?.textContent).toContain("Parcel");
    expect(document.querySelector(".btn-line-note")).toBeNull();
    mounted?.unmount();
    renderRow(pendingLine({ kitchen_note: "" }), true);
    expect(document.querySelector(".ticket-line-note")).toBeNull();
    expect(document.querySelector(".btn-line-note")?.getAttribute("aria-label")).toBe("Add kitchen note for Masala Dosa");
  });

  it("KDS card shows the note in its own callout after the modifiers", () => {
    const order: KdsOrder = {
      id: "o1",
      number: "ORD-9",
      status: "in_kitchen",
      table_label: "T1",
      created_at: "2026-10-17T10:00:00Z",
      lines: [
        { id: "l1", name_snapshot: "Dosa", quantity: "1", status: "preparing", kitchen_note: "Less spicy · for kid", modifiers: ["Egg"] },
        { id: "l2", name_snapshot: "Tea", quantity: "1", status: "preparing", kitchen_note: "  " },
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
    const notes = [...document.querySelectorAll(".line .note")];
    expect(notes).toHaveLength(1);
    expect(notes[0].textContent).toBe("Kitchen note: Less spicy · for kid");
    expect(notes[0].querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
    expect(notes[0].previousElementSibling?.classList.contains("mods")).toBe(true);
  });
});
