// Takeaway token numbers (docs/v2/types/takeaway-tokens.md): pure helpers, the POS ticket
// badge, floor "Find token", KDS card title, receipt block and the admin "Counter tokens" panel.
import { act } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CounterTokensPanel, type TokenSettings } from "@/components/admin/CounterTokensPanel";
import { KdsTicket } from "@/components/kds/KdsTicket";
import { ReceiptView } from "@/components/pos/ReceiptView";
import { TokenBadge } from "@/components/pos/TokenBadge";
import { TokenFinder, type TokenTicket } from "@/components/pos/TokenFinder";
import { ApiError } from "@/lib/apiCore";
import type { Order as KdsOrder } from "@/lib/kds/types";
import {
  findTokenTicket,
  noTokenTicketMessage,
  parseTokenQuery,
  shopUsesTokens,
  shownToken,
  TOKEN_MAX_DEFAULT,
  TOKEN_ON_SYNC,
  TOKEN_QUERY_HINT,
  tokenBadgeText,
  tokenMaxError,
  tokenMaxInput,
  tokenMaxValue,
  tokenSettingsMessage,
  tokenTileParts,
  tokenTileText,
} from "@/lib/pos/tokens";
import type { Receipt } from "@/lib/receipt";

import { click, flush, mount, type Mounted } from "./renderHelpers";

let mounted: Mounted | undefined;

afterEach(() => {
  mounted?.unmount();
  mounted = undefined;
});

/** Let a few awaits inside an async handler resolve. */
async function settle(times = 4) {
  for (let i = 0; i < times; i += 1) await flush();
}

function setInput(el: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
  act(() => {
    setter?.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

const takeaway = (extra: Partial<TokenTicket & { number: string }> = {}) => ({
  id: "o-23",
  number: "ORD-0091",
  status: "open",
  table: null,
  token_number: 23,
  token_label: "Token 23",
  ...extra,
});

describe("shownToken", () => {
  it("shows a takeaway's token when the server labels it", () => {
    expect(shownToken(takeaway())).toBe(23);
    expect(shownToken({ token_number: 7, token_label: "Token 7" })).toBe(7); // KDS / receipt: no `table`
  });

  it("hides dine-in, moved-to-table, tokens-off and older-API orders", () => {
    expect(shownToken(takeaway({ table: "t-4" }))).toBeNull(); // moved onto a table, label not yet blank
    expect(shownToken(takeaway({ token_label: "" }))).toBeNull(); // server says hide (keeps the number)
    expect(shownToken(takeaway({ token_label: "   " }))).toBeNull();
    expect(shownToken(takeaway({ token_number: null, token_label: "" }))).toBeNull(); // tokens off
    expect(shownToken({ table: null })).toBeNull(); // older API: no fields
    expect(shownToken(null)).toBeNull();
    expect(shownToken(undefined)).toBeNull();
  });

  it("never shows a bad number", () => {
    expect(shownToken(takeaway({ token_number: 0 }))).toBeNull();
    expect(shownToken(takeaway({ token_number: -3 }))).toBeNull();
    expect(shownToken(takeaway({ token_number: 2.5 }))).toBeNull();
    expect(shownToken(takeaway({ token_number: undefined }))).toBeNull();
  });
});

describe("display text", () => {
  it("badge: Token 23 / Token on sync / nothing", () => {
    expect(tokenBadgeText(takeaway())).toBe("Token 23");
    expect(tokenBadgeText(takeaway({ table: "t-1", token_label: "" }))).toBe("");
    expect(tokenBadgeText(null, { pending: true })).toBe(TOKEN_ON_SYNC);
    expect(TOKEN_ON_SYNC).toBe("Token on sync");
    expect(tokenBadgeText(null, { pending: true, tokensEnabled: true })).toBe("Token on sync");
    expect(tokenBadgeText(null, { pending: true, tokensEnabled: false })).toBe("");
  });

  it("floor tile leads with the token", () => {
    expect(tokenTileText(takeaway())).toBe("#23 · ORD-0091");
    expect(tokenTileParts(takeaway())).toEqual({ token: "#23", order: "ORD-0091" });
    expect(tokenTileText(takeaway({ token_label: "" }))).toBe("ORD-0091");
    expect(tokenTileParts(takeaway({ token_label: "" }))).toEqual({ token: null, order: "ORD-0091" });
  });

  it("shop setting for queued tiles: unknown → server default on; older API → off", () => {
    expect(shopUsesTokens(null)).toBe(true);
    expect(shopUsesTokens({})).toBe(false);
    expect(shopUsesTokens({ tokens_enabled: false })).toBe(false);
    expect(shopUsesTokens({ tokens_enabled: true })).toBe(true);
  });
});

describe("Find token: parsing and matching", () => {
  it("parses what staff type", () => {
    expect(parseTokenQuery("23")).toBe(23);
    expect(parseTokenQuery(" 23 ")).toBe(23);
    expect(parseTokenQuery("#23")).toBe(23);
    expect(parseTokenQuery("Token 23")).toBe(23);
    expect(parseTokenQuery("token23")).toBe(23);
    expect(parseTokenQuery("007")).toBe(7);
    expect(parseTokenQuery("9999")).toBe(9999);
    for (const bad of ["", " ", "abc", "2.5", "0", "-3", "10000", "23a", "#"]) {
      expect(parseTokenQuery(bad)).toBeNull();
    }
  });

  const strip = [
    takeaway({ id: "new-3", number: "ORD-0120", token_number: 3, token_label: "Token 3" }),
    takeaway(),
    takeaway({ id: "old-3", number: "ORD-0004", token_number: 3, token_label: "Token 3" }),
    takeaway({ id: "billed-5", status: "billed", token_number: 5, token_label: "Token 5" }),
    takeaway({ id: "moved-8", table: "t-2", token_number: 8, token_label: "" }),
  ];

  it("finds the open takeaway ticket with that token", () => {
    expect(findTokenTicket(strip, 23)?.id).toBe("o-23");
    expect(findTokenTicket(strip, "#23")?.id).toBe("o-23");
  });

  it("after a same-day wrap the newest ticket wins (lists are newest first)", () => {
    expect(findTokenTicket(strip, 3)?.id).toBe("new-3");
  });

  it("ignores closed orders, orders moved onto a table and junk", () => {
    expect(findTokenTicket(strip, 5)).toBeNull();
    expect(findTokenTicket(strip, 8)).toBeNull();
    expect(findTokenTicket(strip, 99)).toBeNull();
    expect(findTokenTicket(strip, "abc")).toBeNull();
    expect(findTokenTicket([], 23)).toBeNull();
  });

  it("says which token had no ticket", () => {
    expect(noTokenTicketMessage(23)).toBe("No open ticket with token 23");
  });
});

describe("admin token_max validation", () => {
  it("accepts 0 (never) and 9..9999", () => {
    for (const ok of ["0", "9", "99", "999", "9999", " 500 "]) expect(tokenMaxError(ok)).toBeNull();
  });

  it("refuses 1..8, above 9999 and anything that isn't a whole number", () => {
    expect(tokenMaxError("8")).toMatch(/at least 9/);
    expect(tokenMaxError("1")).toMatch(/at least 9/);
    expect(tokenMaxError("10000")).toMatch(/9999 or less/);
    for (const bad of ["", "abc", "-1", "9.5", "1e3"]) expect(tokenMaxError(bad)).toMatch(/whole number/);
  });

  it("value / form helpers", () => {
    expect(tokenMaxValue(" 250 ")).toBe(250);
    expect(tokenMaxInput({ token_max: 0 })).toBe("0");
    expect(tokenMaxInput({ token_max: 150 })).toBe("150");
    expect(tokenMaxInput({})).toBe(String(TOKEN_MAX_DEFAULT));
    expect(tokenMaxInput(null)).toBe("999");
  });

  it("explains the saved setting", () => {
    expect(tokenSettingsMessage({ tokens_enabled: false })).toMatch(/^Off/);
    expect(tokenSettingsMessage({ tokens_enabled: true, token_max: 999 })).toMatch(/1 to 999/);
    expect(tokenSettingsMessage({ tokens_enabled: true, token_max: 0 })).toMatch(/all day/);
  });
});

describe("TokenBadge (POS ticket header)", () => {
  it("shows a large Token 23 for a takeaway", () => {
    mounted = mount(TokenBadge, { order: takeaway() });
    const badge = document.querySelector(".token-badge");
    expect(badge?.textContent).toBe("Token 23");
    expect(badge?.classList.contains("is-pending")).toBe(false);
  });

  it("Token on sync while queued offline", () => {
    mounted = mount(TokenBadge, { order: null, pending: true });
    expect(document.querySelector(".token-badge.is-pending")?.textContent).toBe("Token on sync");
  });

  it("hidden for dine-in and once the label is empty", () => {
    mounted = mount(TokenBadge, { order: { table: "t-4", token_number: null, token_label: "" } });
    expect(document.querySelector(".token-badge")).toBeNull();
    mounted.unmount();
    mounted = mount(TokenBadge, { order: takeaway({ token_label: "" }) });
    expect(document.querySelector(".token-badge")).toBeNull();
    mounted.unmount();
    mounted = mount(TokenBadge, { order: null, pending: true, tokensEnabled: false });
    expect(document.querySelector(".token-badge")).toBeNull();
  });
});

describe("TokenFinder (floor)", () => {
  const input = () => document.querySelector<HTMLInputElement>(".token-finder input") as HTMLInputElement;
  const submit = () => document.querySelector<HTMLButtonElement>(".token-finder button[type=submit]") as HTMLButtonElement;
  const msg = () => document.querySelector(".token-finder__msg");

  it("is a labelled 48px numeric field", () => {
    mounted = mount(TokenFinder, { orders: [], onOpen: vi.fn() });
    const el = input();
    expect(document.querySelector(`label[for="${el.id}"]`)?.textContent).toBe("Find token");
    expect(el.getAttribute("inputmode")).toBe("numeric");
    expect(msg()?.getAttribute("role")).toBe("status");
  });

  it("opens the matching ticket from the strip without a request", async () => {
    const onOpen = vi.fn();
    const lookup = vi.fn();
    mounted = mount(TokenFinder, { orders: [takeaway()], onOpen, lookup });
    setInput(input(), "23");
    click(submit());
    await settle();
    expect(onOpen).toHaveBeenCalledWith("o-23");
    expect(lookup).not.toHaveBeenCalled();
    expect(input().value).toBe("");
  });

  it("asks the server once when the strip has no match", async () => {
    const onOpen = vi.fn();
    const lookup = vi.fn().mockResolvedValue([takeaway({ id: "o-41", token_number: 41, token_label: "Token 41" })]);
    mounted = mount(TokenFinder, { orders: [takeaway()], onOpen, lookup });
    setInput(input(), "41");
    click(submit());
    await settle();
    expect(lookup).toHaveBeenCalledWith(41);
    expect(onOpen).toHaveBeenCalledWith("o-41");
  });

  it("says No open ticket with token N, keeping what was typed", async () => {
    const onOpen = vi.fn();
    const lookup = vi.fn().mockResolvedValue([]);
    mounted = mount(TokenFinder, { orders: [takeaway()], onOpen, lookup });
    setInput(input(), "77");
    click(submit());
    await settle();
    expect(onOpen).not.toHaveBeenCalled();
    expect(msg()?.textContent).toBe("No open ticket with token 77");
    expect(input().value).toBe("77");
    expect(input().getAttribute("aria-invalid")).toBeNull();
  });

  it("offline: answers from the strip only", async () => {
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    const lookup = vi.fn();
    mounted = mount(TokenFinder, { orders: [], onOpen: vi.fn(), lookup });
    setInput(input(), "12");
    click(submit());
    await settle();
    expect(lookup).not.toHaveBeenCalled();
    expect(msg()?.textContent).toBe("No open ticket with token 12");
  });

  it("a dropped connection falls back to the no-match answer; a refusal shows its Ref", async () => {
    const lookup = vi.fn().mockRejectedValueOnce(new ApiError(0, "network_error", "Offline"));
    mounted = mount(TokenFinder, { orders: [], onOpen: vi.fn(), lookup });
    setInput(input(), "12");
    click(submit());
    await settle();
    expect(msg()?.textContent).toBe("No open ticket with token 12");

    lookup.mockRejectedValueOnce(new ApiError(403, "forbidden", "Not allowed (Ref: req-9)", "req-9"));
    click(submit());
    await settle();
    expect(msg()?.textContent).toBe("Not allowed (Ref: req-9)");
    expect(msg()?.classList.contains("is-error")).toBe(true);
  });

  it("not a number → hint and the field is marked invalid", async () => {
    const lookup = vi.fn();
    mounted = mount(TokenFinder, { orders: [takeaway()], onOpen: vi.fn(), lookup });
    setInput(input(), "abc");
    click(submit());
    await settle();
    expect(msg()?.textContent).toBe(TOKEN_QUERY_HINT);
    expect(input().getAttribute("aria-invalid")).toBe("true");
    expect(lookup).not.toHaveBeenCalled();
    setInput(input(), "2");
    expect(msg()?.textContent).toBe("");
  });
});

describe("KdsTicket token title", () => {
  const base: KdsOrder = {
    id: "k1",
    number: "ORD-0091",
    status: "in_kitchen",
    table_label: "Parcel · Ali",
    created_at: "2026-10-17T10:00:00Z",
    lines: [{ id: "l1", name_snapshot: "Dosa", quantity: "2", status: "preparing", kitchen_note: "" }],
  };

  function render(order: KdsOrder) {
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
  }

  it("takeaway: big number titled Token, order number secondary", () => {
    render({ ...base, token_number: 23, token_label: "Token 23" });
    const article = document.querySelector("article") as HTMLElement;
    const heading = document.getElementById(article.getAttribute("aria-labelledby") || "") as HTMLElement;
    expect(heading.tagName).toBe("H2");
    expect(heading.textContent).toBe("Token 23");
    expect(heading.querySelector(".token-num")?.textContent).toBe("23");
    expect(heading.querySelector(".token-label")?.textContent).toBe("Token");
    expect(document.querySelector(".num-secondary")?.textContent).toBe("ORD-0091");
    expect(document.querySelector(".ticket-head .table")?.textContent).toBe("Parcel · Ali");
  });

  it("dine-in (and older API) cards are unchanged", () => {
    render({ ...base, table_label: "T4", token_number: null, token_label: "" });
    expect(document.querySelector(".ticket-head .num")?.textContent).toBe("ORD-0091");
    expect(document.querySelector(".token-num")).toBeNull();
    mounted?.unmount();
    render({ ...base, table_label: "T4" });
    expect(document.querySelector(".ticket-head .num")?.textContent).toBe("ORD-0091");
    expect(document.querySelector(".ticket-head--token")).toBeNull();
  });
});

describe("ReceiptView token block", () => {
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
      table_label: "Takeaway",
      order_number: "ORD-0091",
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
      lines: [],
      subtotal: "0.00",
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

  it.each(["58", "80"] as const)("prints TOKEN 23 right under the header (%s mm)", (paper) => {
    mounted = mount(ReceiptView, { receipt: receipt({ token_number: 23, token_label: "Token 23" }), paper });
    const block = document.querySelector(".rcpt-token");
    expect(block?.previousElementSibling?.classList.contains("rcpt-head")).toBe(true);
    expect(block?.querySelector(".rcpt-token-label")?.textContent).toBe("Token");
    expect(block?.querySelector(".rcpt-token-num")?.textContent).toBe("23");
    expect(block?.textContent).toBe("Token 23"); // shown as TOKEN 23 (CSS uppercase)
  });

  it("no block for dine-in, a moved order or an older payload", () => {
    mounted = mount(ReceiptView, { receipt: receipt({ token_number: null, token_label: "" }), paper: "80" });
    expect(document.querySelector(".rcpt-token")).toBeNull();
    mounted.unmount();
    mounted = mount(ReceiptView, { receipt: receipt(), paper: "58" });
    expect(document.querySelector(".rcpt-token")).toBeNull();
  });
});

describe("CounterTokensPanel (admin)", () => {
  const toggle = () => document.querySelector<HTMLInputElement>(".sp-tokens input[type=checkbox]") as HTMLInputElement;
  const maxInput = () => document.getElementById("sp-token_max") as HTMLInputElement;
  const saveBtn = () => document.querySelector<HTMLButtonElement>(".sp-token-max button[type=submit]");

  type Save = (body: TokenSettings) => Promise<TokenSettings>;

  function render(settings: TokenSettings, opts: { canEdit?: boolean; save?: Save } = {}) {
    const save = vi.fn<Save>(opts.save ?? (async (body) => ({ ...settings, ...body })));
    const onSaved = vi.fn();
    mounted = mount(CounterTokensPanel, { settings, canEdit: opts.canEdit ?? true, save, onSaved });
    return { save, onSaved };
  }

  it("labelled toggle + Restart after field with the saved value", () => {
    render({ tokens_enabled: true, token_max: 999 });
    expect(document.querySelector("#sp-tokens-title")?.textContent).toBe("Counter tokens");
    expect(toggle().checked).toBe(true);
    expect(toggle().closest("label")?.textContent).toContain("Token numbers");
    expect(document.querySelector('label[for="sp-token_max"]')?.textContent).toBe("Restart after");
    expect(maxInput().value).toBe("999");
    expect(maxInput().getAttribute("inputmode")).toBe("numeric");
  });

  it("the toggle saves on change, only the flag", async () => {
    const { save, onSaved } = render({ tokens_enabled: true, token_max: 999 });
    click(toggle());
    await settle();
    expect(save).toHaveBeenCalledWith({ tokens_enabled: false });
    expect(onSaved).toHaveBeenCalledWith({ tokens_enabled: false, token_max: 999 });
    expect(document.querySelector(".sp-tokens [role=status]")?.textContent).toMatch(/^Off/);
  });

  it("Restart after: inline error for 1..8, nothing sent", async () => {
    const { save } = render({ tokens_enabled: true, token_max: 999 });
    setInput(maxInput(), "5");
    click(saveBtn() as HTMLButtonElement);
    await settle();
    expect(save).not.toHaveBeenCalled();
    expect(document.getElementById("sp-token_max-err")?.textContent).toMatch(/at least 9/);
    expect(maxInput().getAttribute("aria-invalid")).toBe("true");
    expect(maxInput().getAttribute("aria-describedby")).toBe("sp-token_max-err");
  });

  it("Restart after: saves 0 (never) and 250", async () => {
    const { save, onSaved } = render({ tokens_enabled: true, token_max: 999 });
    setInput(maxInput(), "0");
    click(saveBtn() as HTMLButtonElement);
    await settle();
    expect(save).toHaveBeenCalledWith({ token_max: 0 });
    expect(onSaved).toHaveBeenLastCalledWith({ tokens_enabled: true, token_max: 0 });
    expect(maxInput().value).toBe("0");
    setInput(maxInput(), "250");
    click(saveBtn() as HTMLButtonElement);
    await settle();
    expect(save).toHaveBeenLastCalledWith({ token_max: 250 });
    expect(document.querySelector(".sp-tokens [role=status]")?.textContent).toMatch(/1 to 250/);
  });

  it("shows the server's field error", async () => {
    const save = vi.fn<Save>().mockRejectedValue(
      new ApiError(400, "validation_error", "Invalid", "req-1", { token_max: "token_max must be 0 or 9 to 9999" }),
    );
    render({ tokens_enabled: true, token_max: 999 }, { save });
    setInput(maxInput(), "250");
    click(saveBtn() as HTMLButtonElement);
    await settle();
    expect(document.getElementById("sp-token_max-err")?.textContent).toBe("token_max must be 0 or 9 to 9999");
  });

  it("read-only for staff who can't change shop settings", () => {
    render({ tokens_enabled: true, token_max: 999 }, { canEdit: false });
    expect(toggle().disabled).toBe(true);
    expect(maxInput().disabled).toBe(true);
    expect(saveBtn()).toBeNull();
  });
});
