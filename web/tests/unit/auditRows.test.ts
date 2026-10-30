import { createElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AuditRow, NeedsLookCard, AuditPager } from "@/components/admin/AuditRow";
import {
  AUDIT_KINDS,
  auditCounts,
  canFilterByWho,
  detailMoneyDelta,
  formatMoneyTokens,
  formatSignedMoney,
  isAuditTabKind,
  kindChipClass,
  kindLabel,
  moneyBeforeAfter,
  moneyTone,
  pageCount,
  pagingText,
  rowDay,
  rowTime,
  splitMoneyTokens,
  whoActivityLabel,
  type OpsActivityRow,
} from "@/lib/admin/auditRows";
import {
  activityApiQuery,
  activityFiltersFromSearch,
  activityMeta,
  activitySearch,
  needsLookHeading,
  shopActivityHref,
} from "@/lib/admin/opsActivity";

import { click, mount, type Mounted } from "./renderHelpers";

/** Mazak's real removal, as the plain-row API sends it (audit.md § Plain rows). */
const REMOVAL: OpsActivityRow = {
  id: "a1",
  created_at: "2026-10-30T17:12:00Z", // 10:42 pm IST
  kind: "money_lost",
  label: "Item removed",
  who: "Shabeer",
  text: "removed 1× Peri peri alfaham mandhi (Quarter) from Table 4's bill",
  note: "Wrong item · OK'd by Siju",
  money: { delta: "-240.00", before: "500.00", after: "260.00" },
  details: [
    { label: "Bill total", value: "{m:500.00} → {m:260.00}" },
    { label: "Reason", value: "Wrong item" },
    { label: "Kitchen", value: "Not sent to the kitchen yet" },
    { label: "OK'd by", value: "Siju (manager)" },
    { label: "Bill", value: "Table 4 · open bill" },
  ],
  needs_look: "",
  actor: { id: "u-shabeer", name: "Shabeer", role: "cashier" },
  approver: { id: "u-siju", name: "Siju", role: "manager" },
  shop: { id: "t-mazak", name: "Mazak", slug: "mazak", currency_code: "INR", audit_visible: true },
  technical: {
    action: "invoice.remove_items",
    object_type: "Invoice",
    object_id: "67a1ffe0-b4b7-4086-856e-8b65de9e2206",
    request_id: "2e861ef3-0769-4f7d",
    payload: { reason: "Wrong item", removed_value: "240.00" },
  },
};

const REFUND: OpsActivityRow = {
  ...REMOVAL,
  id: "a2",
  created_at: "2026-10-30T16:10:00Z", // 9:40 pm IST
  label: "Refund",
  who: "Owner",
  text: "refunded {m:150.00} in cash",
  note: "Cold food",
  money: { delta: "-150.00", before: null, after: null },
  details: [],
  needs_look: "Refund",
  shop: { id: "t-bdc", name: "Big Day Cafe", slug: "bigdaycafe", currency_code: "INR", audit_visible: false },
};

describe("kinds (audit.md § Kinds)", () => {
  it("labels every tab kind like the design", () => {
    expect(AUDIT_KINDS.map(kindLabel)).toEqual([
      "Money lost",
      "Money in",
      "Cash & day",
      "Menu & stock",
      "Staff",
      "Settings",
      "Sign-ins",
      "Orders & KOT",
    ]);
    expect(kindLabel("other")).toBe("Other");
    expect(kindLabel("something_new")).toBe("Other");
  });

  it("gives each kind its chip colour; other is the quiet grey", () => {
    expect(kindChipClass("money_lost")).toBe("act-chip act-k-lost");
    expect(kindChipClass("money_in")).toBe("act-chip act-k-in");
    expect(kindChipClass("cash_day")).toBe("act-chip act-k-cash");
    expect(kindChipClass("sign_in")).toBe("act-chip act-k-sign");
    expect(kindChipClass("orders")).toBe("act-chip act-k-kot");
    expect(kindChipClass("other")).toBe("act-chip act-k-kot");
  });

  it("knows which kinds have a tab", () => {
    expect(isAuditTabKind("settings")).toBe(true);
    expect(isAuditTabKind("other")).toBe(false);
    expect(isAuditTabKind("voids")).toBe(false);
  });

  it("reads meta.counts and skips junk", () => {
    expect(auditCounts({ all: 169, money_lost: "3", orders: 43, junk: 1, menu: "x" })).toEqual({
      all: 169,
      money_lost: 3,
      orders: 43,
    });
    expect(auditCounts(null)).toEqual({});
  });
});

describe("money tokens (the server never prints a currency symbol)", () => {
  it("formats {m:} tokens with the shop's currency, whole amounts without decimals", () => {
    expect(formatMoneyTokens("{m:500.00} → {m:260.00}", "INR")).toBe("₹500 → ₹260");
    expect(formatMoneyTokens("changed Chicken madhooth (Full) from {m:1200.00} to {m:1280.00}", "INR")).toBe(
      "changed Chicken madhooth (Full) from ₹1,200 to ₹1,280",
    );
    expect(formatMoneyTokens("gave {m:82.50} off", "INR")).toBe("gave ₹82.50 off");
    expect(formatMoneyTokens("refunded {m:150.00}", "AED")).toMatch(/AED\s?150/);
    expect(formatMoneyTokens("no money here", "INR")).toBe("no money here");
    expect(formatMoneyTokens("", "INR")).toBe("");
  });

  it("splits text and money so money can be bold", () => {
    expect(splitMoneyTokens("Bill {m:500.00} → {m:260.00}.", "INR")).toEqual([
      { type: "text", text: "Bill " },
      { type: "money", text: "₹500", amount: "500.00" },
      { type: "text", text: " → " },
      { type: "money", text: "₹260", amount: "260.00" },
      { type: "text", text: "." },
    ]);
  });

  it("signs the delta red/green with a real minus sign", () => {
    expect(moneyTone("-240.00")).toBe("minus");
    expect(moneyTone("1640.00")).toBe("plus");
    expect(moneyTone("0.00")).toBe("zero");
    expect(formatSignedMoney("-240.00", "INR")).toBe("−₹240");
    expect(formatSignedMoney("1640.00", "INR")).toBe("+₹1,640");
    expect(formatSignedMoney("-82.50", "INR")).toBe("−₹82.50");
    expect(formatSignedMoney("0", "INR")).toBe("₹0");
  });

  it("shows before → after only when both are there", () => {
    expect(moneyBeforeAfter(REMOVAL.money, "INR")).toBe("₹500 → ₹260");
    expect(moneyBeforeAfter(REFUND.money, "INR")).toBe("");
    expect(moneyBeforeAfter(null, "INR")).toBe("");
  });

  it("adds the delta to the detail that is the row's before → after", () => {
    expect(detailMoneyDelta(REMOVAL.details[0], REMOVAL.money)).toBe("-240.00");
    expect(detailMoneyDelta(REMOVAL.details[1], REMOVAL.money)).toBeNull();
    expect(detailMoneyDelta({ label: "Price", value: "{m:1200.00} → {m:1280.00}" }, REMOVAL.money)).toBeNull();
    expect(detailMoneyDelta(REMOVAL.details[0], null)).toBeNull();
  });
});

describe("who and when", () => {
  it("offers '<who>'s activity' only for a shop person", () => {
    expect(canFilterByWho(REMOVAL)).toBe(true);
    expect(canFilterByWho({ ...REMOVAL, who: "MeelMate" })).toBe(false);
    expect(canFilterByWho({ ...REMOVAL, who: "", actor: null })).toBe(false);
    expect(whoActivityLabel("Shabeer")).toBe("Shabeer’s activity");
  });

  it("shows 12-hour times and short days in the given timezone", () => {
    expect(rowTime(REMOVAL.created_at, "Asia/Kolkata")).toBe("10:42 pm");
    expect(rowDay("2026-10-30T19:00:00Z", "Asia/Kolkata")).toBe("31 Oct");
    expect(rowTime("not a date", "Asia/Kolkata")).toBe("");
  });

  it("pages like 'Page x of y · n entries'", () => {
    expect(pageCount(212, 50)).toBe(5);
    expect(pageCount(0, 50)).toBe(1);
    expect(pagingText(2, 5, 212)).toBe("Page 2 of 5 · 212 entries");
    expect(pagingText(1, 1, 1)).toBe("Page 1 of 1 · 1 entry");
  });
});

describe("Superadmin Activity filters in the link (audit.md § Superadmin Activity)", () => {
  const today = "2026-10-30";

  it("no dates = today; kind and staff come from the link", () => {
    expect(activityFiltersFromSearch("", today)).toEqual({
      shop: "",
      from: today,
      to: today,
      kind: "",
      actor: "",
    });
    expect(activityFiltersFromSearch("?shop=t1&from=2026-10-01&to=2026-10-29&kind=money_lost&actor=u1", today)).toEqual({
      shop: "t1",
      from: "2026-10-01",
      to: "2026-10-29",
      kind: "money_lost",
      actor: "u1",
    });
  });

  it("drops staff without a shop, unknown kinds and bad dates; fills a missing end", () => {
    expect(activityFiltersFromSearch("?actor=u1&kind=voids&from=1-10-2026", today)).toEqual({
      shop: "",
      from: today,
      to: today,
      kind: "",
      actor: "",
    });
    expect(activityFiltersFromSearch("?from=2026-10-20", today)).toMatchObject({ from: "2026-10-20", to: today });
    expect(activityFiltersFromSearch("?to=2026-10-20", today)).toMatchObject({ from: "2026-10-20", to: "2026-10-20" });
    expect(activityFiltersFromSearch("?from=2026-10-29&to=2026-10-01", today)).toMatchObject({
      from: "2026-10-01",
      to: "2026-10-29",
    });
  });

  it("writes a short link (defaults left out) and round-trips", () => {
    const base = { shop: "", from: today, to: today, kind: "" as const, actor: "" };
    expect(activitySearch(base, today)).toBe("");
    const picked = { shop: "t1", from: "2026-10-29", to: "2026-10-29", kind: "sign_in" as const, actor: "u1" };
    const search = activitySearch(picked, today);
    expect(search).toBe("?shop=t1&from=2026-10-29&to=2026-10-29&kind=sign_in&actor=u1");
    expect(activityFiltersFromSearch(search, today)).toEqual(picked);
    expect(shopActivityHref("t1")).toBe("/superadmin/activity?shop=t1");
  });

  it("always sends dates to the API; staff only with a shop", () => {
    expect(activityApiQuery({ shop: "", from: today, to: today, kind: "", actor: "u1" }, 2)).toBe(
      "page=2&page_size=50&from=2026-10-30&to=2026-10-30",
    );
    expect(activityApiQuery({ shop: "t1", from: today, to: today, kind: "orders", actor: "u1" }, 1)).toBe(
      "page=1&page_size=50&shop=t1&from=2026-10-30&to=2026-10-30&kind=orders&actor=u1",
    );
  });

  it("reads meta defensively", () => {
    const m = activityMeta({
      page: 1,
      page_size: 50,
      total: 169,
      counts: { all: 169, money_lost: 3 },
      needs_look: { count: 12, rows: [REFUND] },
      shops: [{ id: "t1", name: "Mazak", slug: "mazak", audit_visible: true }],
    });
    expect(m.total).toBe(169);
    expect(m.counts).toEqual({ all: 169, money_lost: 3 });
    expect(m.needsLook.count).toBe(12);
    expect(m.needsLook.rows).toHaveLength(1);
    expect(m.shops).toHaveLength(1);
    expect(m.staff).toEqual([]);
    expect(activityMeta({})).toMatchObject({ page: 1, pageSize: 50, total: 0, needsLook: { count: 0, rows: [] } });
  });

  it("titles the cards 'Needs a look today · N'", () => {
    expect(needsLookHeading(4, true)).toBe("Needs a look today · 4");
    expect(needsLookHeading(0, false)).toBe("Needs a look · 0");
  });
});

describe("<AuditRow>", () => {
  let mounted: Mounted | null = null;
  afterEach(() => {
    mounted?.unmount();
    mounted = null;
  });

  function renderRow(props: Partial<Parameters<typeof AuditRow>[0]> = {}) {
    const onToggle = vi.fn();
    mounted = mount(
      (p: Parameters<typeof AuditRow>[0]) => createElement("ul", null, createElement(AuditRow, p)),
      {
        row: REMOVAL,
        currency: "INR",
        timeZone: "Asia/Kolkata",
        showDay: false,
        open: false,
        onToggle,
        ...props,
      },
    );
    return { el: mounted.container, onToggle };
  }

  it("reads as one sentence with the money on the right", () => {
    const { el, onToggle } = renderRow({ shop: REMOVAL.shop });
    const toggle = el.querySelector("button.act-row-toggle")!;
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(el.querySelector(".act-t")?.textContent).toBe("10:42 pm");
    expect(el.querySelector(".act-shop")?.textContent).toBe("Mazak");
    expect(el.querySelector(".act-logoff")).toBeNull();
    expect(el.querySelector(".act-chip")?.className).toBe("act-chip act-k-lost");
    expect(el.querySelector(".act-what")?.textContent).toBe(
      "Mazak Item removed Shabeer removed 1× Peri peri alfaham mandhi (Quarter) from Table 4's bill · Wrong item · OK'd by Siju",
    );
    expect(el.querySelector(".act-money")?.className).toBe("act-money is-minus");
    expect(el.querySelector(".act-money")?.textContent).toBe("−₹240₹500 → ₹260");
    expect(el.querySelector(".act-open")).toBeNull();
    click(toggle);
    expect(onToggle).toHaveBeenCalledWith("a1");
  });

  it("opens to the details, '<who>'s activity' and closed Technical details", () => {
    const onWhoActivity = vi.fn();
    const { el } = renderRow({ open: true, technical: REMOVAL.technical, onWhoActivity });
    expect(el.querySelector("button.act-row-toggle")?.getAttribute("aria-expanded")).toBe("true");
    const dts = [...el.querySelectorAll(".act-detail dt")].map((n) => n.textContent);
    expect(dts).toEqual(["Bill total", "Reason", "Kitchen", "OK'd by", "Bill"]);
    const billTotal = el.querySelector(".act-detail dd")!;
    expect(billTotal.textContent).toBe("₹500 → ₹260 −₹240");
    expect(billTotal.querySelectorAll("b.act-amt")).toHaveLength(2);
    expect(billTotal.querySelector(".act-delta")?.className).toBe("act-delta is-minus");
    const tech = el.querySelector("details.act-tech") as HTMLDetailsElement;
    expect(tech.open).toBe(false);
    expect(tech.textContent).toContain("invoice.remove_items");
    expect(tech.textContent).toContain("Invoice 67a1ffe0-b4b7-4086-856e-8b65de9e2206");
    expect(tech.textContent).toContain("2e861ef3-0769-4f7d");
    expect(tech.querySelector("pre")?.textContent).toContain('"removed_value": "240.00"');
    const who = el.querySelector(".act-links button")!;
    expect(who.textContent).toBe("Shabeer’s activity");
    click(who);
    expect(onWhoActivity).toHaveBeenCalledWith(REMOVAL);
  });

  it("a deleted shop (null log switch) gets its name but no 'log off' tag", () => {
    const { el } = renderRow({
      shop: { id: "t-old", name: "Old Cafe", slug: "oldcafe", currency_code: null, audit_visible: null },
    });
    expect(el.querySelector(".act-shop")?.textContent).toBe("Old Cafe");
    expect(el.querySelector(".act-logoff")).toBeNull();
  });

  it("shop page: no shop tag, no Technical details, no who button without a handler", () => {
    const { el } = renderRow({ open: true });
    expect(el.querySelector(".act-shop")).toBeNull();
    expect(el.querySelector("details.act-tech")).toBeNull();
    expect(el.querySelector(".act-links")).toBeNull();
  });

  it("flags 'needs a look', tags a shop with its log off and formats money in the sentence", () => {
    const { el } = renderRow({ row: REFUND, shop: REFUND.shop, showDay: true });
    expect(el.querySelector(".act-logoff")?.textContent).toBe("log off");
    expect(el.querySelector(".act-flag")?.textContent).toBe("● needs a look");
    expect(el.querySelector(".act-what")?.textContent).toContain("Owner refunded ₹150 in cash · Cold food");
    expect(el.querySelector(".act-t")?.textContent).toBe("9:40 pm30 Oct");
    expect(el.querySelector(".act-money")?.textContent).toBe("−₹150");
  });
});

describe("<NeedsLookCard> and <AuditPager>", () => {
  let mounted: Mounted | null = null;
  afterEach(() => {
    mounted?.unmount();
    mounted = null;
  });

  it("card: reason, sentence, 'Shop · time'", () => {
    mounted = mount(
      (p: Parameters<typeof NeedsLookCard>[0]) => createElement("ul", null, createElement(NeedsLookCard, p)),
      { row: REFUND, currency: "INR", timeZone: "Asia/Kolkata", showDay: false, shopName: "Big Day Cafe" },
    );
    const el = mounted.container;
    expect(el.querySelector(".act-why")?.textContent).toBe("Refund");
    expect(el.querySelector(".act-s")?.textContent).toBe("Owner refunded ₹150 in cash · Cold food");
    expect(el.querySelector(".act-m")?.textContent).toBe("Big Day Cafe · 9:40 pm");
  });

  it("pager: Previous / Next around 'Page x of y · n entries'", () => {
    const onPage = vi.fn();
    mounted = mount(AuditPager, { page: 1, pageSize: 50, total: 120, onPage });
    const el = mounted.container;
    const [prev, next] = [...el.querySelectorAll("button")] as HTMLButtonElement[];
    expect(prev.disabled).toBe(true);
    expect(el.querySelector(".act-pager-text")?.textContent).toBe("Page 1 of 3 · 120 entries");
    click(next);
    expect(onPage).toHaveBeenCalledWith(2);
  });

  it("pager: hidden with no entries, no buttons on one page", () => {
    mounted = mount(AuditPager, { page: 1, pageSize: 50, total: 0, onPage: () => {} });
    expect(mounted.container.innerHTML).toBe("");
    mounted.unmount();
    mounted = mount(AuditPager, { page: 1, pageSize: 50, total: 7, onPage: () => {} });
    expect(mounted.container.querySelectorAll("button")).toHaveLength(0);
    expect(mounted.container.textContent).toBe("Page 1 of 1 · 7 entries");
  });
});
