// Admin → Orders → All orders helpers (docs/v2/types/reporting.md § Orders history): query,
// meta, state pill, insight tags, items line, times, summary strip and the tab / bill links.
import { describe, expect, it } from "vitest";

import {
  ageText,
  billIdFromParam,
  cardItems,
  hasNarrowingFilter,
  itemCountText,
  minutesText,
  noBillText,
  orderBillHref,
  orderItemsText,
  orderPill,
  ordersCountText,
  ordersQuery,
  ordersTabFromSearch,
  ordersTabHref,
  ordersWaiterOptions,
  orderSubLine,
  orderTags,
  orderTimesText,
  paidByText,
  plainQty,
  readOrdersMeta,
  summaryTiles,
  type OrderHistoryRow,
} from "@/lib/admin/ordersHistory";
import { formatMoney } from "@/lib/admin/dayReport";
import { formatDateTime, formatTime } from "@/lib/datetime";

function row(over: Partial<OrderHistoryRow> = {}): OrderHistoryRow {
  return {
    id: "o-1",
    number: "ORD-0412",
    state: "paid",
    status: "billed",
    table_label: "T4",
    token_label: "",
    is_parcel: false,
    is_quick_bill: false,
    taken_by: { id: "u-1", username: "Rahul", role: "waiter" },
    created_at: "2026-10-31T06:35:00Z",
    paid_at: "2026-10-31T07:11:00Z",
    bill_printed_at: null,
    items: [],
    items_more: 0,
    quantity: "0.000",
    total: "0.00",
    amount_due: "0.00",
    currency_code: "INR",
    payments: [],
    bill: null,
    minutes_to_paid: null,
    kitchen_minutes: null,
    kitchen_slow: false,
    discount: "0.00",
    voided_items: 0,
    reprints: 0,
    sent_to_kitchen: false,
    ...over,
  };
}

const NO_FILTERS = { from: "2026-10-31", to: "2026-10-31", state: "", kind: "", takenBy: "" } as const;

describe("orders query", () => {
  it("sends the dates, page and only the filters that are set", () => {
    expect(ordersQuery({ ...NO_FILTERS })).toBe("from=2026-10-31&to=2026-10-31&limit=60&offset=0");
    expect(
      ordersQuery({ from: "2026-10-01", to: "2026-10-31", state: "unpaid", kind: "token", takenBy: "none" }, 60),
    ).toBe("from=2026-10-01&to=2026-10-31&state=unpaid&kind=token&taken_by=none&limit=60&offset=60");
    expect(ordersQuery({ ...NO_FILTERS, takenBy: "u-1" }, -5, 20)).toContain("taken_by=u-1&limit=20&offset=0");
  });

  it("knows when a state, kind or waiter narrows the list", () => {
    expect(hasNarrowingFilter({ ...NO_FILTERS })).toBe(false);
    expect(hasNarrowingFilter({ ...NO_FILTERS, kind: "parcel" })).toBe(true);
    expect(hasNarrowingFilter({ ...NO_FILTERS, takenBy: "me" })).toBe(true);
  });
});

describe("orders meta", () => {
  it("reads counts and summary, numbers or strings", () => {
    const meta = readOrdersMeta({
      count: 64,
      limit: 60,
      offset: 0,
      date_from: "2026-10-31",
      date_to: "2026-10-31",
      timezone: "Asia/Kolkata",
      counts: { all: 64, open: 5, unpaid: 3, paid: 54, cancelled: "2" },
      summary: {
        paid_total: "18450.00",
        paid_orders: 54,
        average_bill: "341.67",
        usual_minutes_to_paid: 24.2,
        usual_kitchen_minutes: null,
        currency_code: "INR",
      },
    });
    expect(meta?.count).toBe(64);
    expect(meta?.counts).toEqual({ all: 64, open: 5, unpaid: 3, paid: 54, cancelled: 2 });
    expect(meta?.summary).toEqual({
      paid_total: "18450.00",
      paid_orders: 54,
      average_bill: "341.67",
      usual_minutes_to_paid: 24.2,
      usual_kitchen_minutes: null,
      currency_code: "INR",
    });
  });

  it("is null when the API sent no meta for the list", () => {
    expect(readOrdersMeta({})).toBeNull();
    expect(readOrdersMeta(undefined)).toBeNull();
    expect(readOrdersMeta({ count: 3 })?.summary).toBeNull();
  });
});

describe("state pill", () => {
  const now = new Date("2026-10-31T10:00:00Z");

  it("paid: the methods, biggest first, split joined with +", () => {
    expect(orderPill(row({ payments: [{ method: "upi", amount: "340.00" }] }), now)).toEqual({
      text: "Paid · UPI",
      tone: "ok",
    });
    expect(
      orderPill(
        row({
          payments: [
            { method: "cash", amount: "200.00" },
            { method: "upi", amount: "140.00" },
          ],
        }),
        now,
      ).text,
    ).toBe("Paid · Cash + UPI");
    // A complimentary bill has no payment.
    expect(orderPill(row({ payments: [] }), now).text).toBe("Paid");
  });

  it("unpaid: how long since the bill was printed", () => {
    expect(orderPill(row({ state: "unpaid", bill_printed_at: "2026-10-31T07:45:00Z" }), now)).toEqual({
      text: "Unpaid · 2 h",
      tone: "warn",
    });
    expect(orderPill(row({ state: "unpaid", bill_printed_at: null }), now).text).toBe("Unpaid");
  });

  it("open and cancelled", () => {
    expect(orderPill(row({ state: "open" }), now)).toEqual({ text: "Open", tone: "neutral" });
    expect(orderPill(row({ state: "cancelled" }), now)).toEqual({ text: "Cancelled", tone: "bad" });
  });

  it("says ages and durations plainly", () => {
    expect(ageText("2026-10-31T09:59:40Z", now)).toBe("under 1 min");
    expect(ageText("2026-10-31T09:48:00Z", now)).toBe("12 min");
    expect(ageText("2026-10-28T08:00:00Z", now)).toBe("3 d");
    expect(minutesText(0.4)).toBe("under 1 min");
    expect(minutesText(36.2)).toBe("36 min");
    expect(minutesText(59.6)).toBe("1 h");
    expect(minutesText(65)).toBe("1 h 05 min");
    expect(paidByText([{ method: "cash", amount: "0.00" }])).toBe("");
  });
});

describe("tags", () => {
  it("a paid order: done in, kitchen, discount, voids and reprints, in the design's order", () => {
    const tags = orderTags(
      row({
        minutes_to_paid: 36.4,
        kitchen_minutes: 22,
        kitchen_slow: true,
        discount: "10.00",
        voided_items: 2,
        reprints: 2,
      }),
    );
    expect(tags.map((t) => [t.text, t.tone])).toEqual([
      ["Done in 36 min", "neutral"],
      ["Kitchen 22 min · slow", "warn"],
      [`Discount ${formatMoney("INR", "10.00")}`, "warn"],
      ["2 items voided", "bad"],
      ["Bill reprinted 2×", "neutral"],
    ]);
  });

  it("singular void, normal kitchen, under a minute", () => {
    const tags = orderTags(row({ minutes_to_paid: 0.5, kitchen_minutes: 11, voided_items: 1 }));
    expect(tags.map((t) => t.text)).toEqual(["Done in under 1 min", "Kitchen 11 min", "1 item voided"]);
    expect(tags[1].tone).toBe("neutral");
  });

  it("open with a printed bill; cancelled after the kitchen started", () => {
    expect(orderTags(row({ state: "open", bill_printed_at: "2026-10-31T07:00:00Z" })).map((t) => t.text)).toEqual([
      "Bill printed",
    ]);
    expect(orderTags(row({ state: "unpaid", bill_printed_at: "2026-10-31T07:00:00Z" }))).toEqual([]);
    expect(orderTags(row({ state: "cancelled", sent_to_kitchen: true }))).toEqual([
      { key: "sent", text: "Sent to kitchen, then cancelled", tone: "bad" },
    ]);
    expect(orderTags(row({ state: "cancelled", sent_to_kitchen: false }))).toEqual([]);
    // Cancelling voids every line: no "N items voided" next to "Cancelled".
    expect(orderTags(row({ state: "cancelled", sent_to_kitchen: true, voided_items: 3 })).map((t) => t.key)).toEqual([
      "sent",
    ]);
  });

  it("no discount tag at zero, the shop's currency otherwise", () => {
    expect(orderTags(row({ discount: "0.00" }))).toEqual([]);
    const aed = orderTags(row({ discount: "5.50", currency_code: "AED" }));
    expect(aed[0].text).toBe(`Discount ${formatMoney("AED", "5.50")}`);
    expect(aed[0].text).not.toContain("₹");
  });
});

describe("items and counts", () => {
  const items = [
    { name: "Chicken biriyani", quantity: "2.000", modifiers: ["Extra raita"] },
    { name: "Lime soda", quantity: "1.000", modifiers: [] },
    { name: "Porotta", quantity: "0.500", modifiers: [] },
    { name: "Tea", quantity: "1.000", modifiers: [] },
  ];

  it("names the first three lines, then + N more (counting lines past the API's six)", () => {
    expect(orderItemsText(row({ items, items_more: 0 }))).toBe(
      "2 × Chicken biriyani (Extra raita), 1 × Lime soda, 0.5 × Porotta, + 1 more",
    );
    expect(cardItems(row({ items, items_more: 3 })).more).toBe(4);
    expect(orderItemsText(row({ items: items.slice(1, 2) }))).toBe("1 × Lime soda");
    expect(orderItemsText(row({ items: [], items_more: 2 }))).toBe("+ 2 more");
  });

  it("item count without trailing zeros", () => {
    expect(plainQty("2.000")).toBe("2");
    expect(itemCountText("5.000")).toBe("5 items");
    expect(itemCountText("1.000")).toBe("1 item");
    expect(itemCountText("2.500")).toBe("2.5 items");
  });

  it("count line", () => {
    expect(ordersCountText(60, 64)).toBe("Showing 60 of 64 orders");
    expect(ordersCountText(64, 64)).toBe("64 orders");
    expect(ordersCountText(1, 1)).toBe("1 order");
  });
});

describe("sub line and times", () => {
  it("number · waiter · taken → paid", () => {
    const r = row();
    expect(orderSubLine(r, "T4")).toBe(
      `ORD-0412 · Rahul · ${formatTime(r.created_at)} → ${formatTime(r.paid_at)}`,
    );
  });

  it("no paid time unless paid; no waiter when not recorded; no number twice", () => {
    const open = row({ state: "open", paid_at: null, taken_by: null, table_label: "" });
    expect(orderSubLine(open, "ORD-0412")).toBe(formatTime(open.created_at));
    expect(orderTimesText(row({ state: "unpaid" }))).toBe(formatTime(row().created_at));
  });

  it("a range of days puts the day first", () => {
    const r = row({ state: "open" });
    expect(orderTimesText(r, true)).toBe(formatDateTime(r.created_at, "—", { year: undefined }));
  });
});

describe("bill link", () => {
  it("links a card with a bill to Bills & refunds, else says why there is none", () => {
    const id = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b";
    expect(orderBillHref(row({ bill: { id, number: "INV-12", count: 1 } }))).toBe(`/admin/bills?bill=${id}`);
    expect(orderBillHref(row())).toBeNull();
    expect(noBillText(row({ state: "open" }))).toBe("No bill yet");
    expect(noBillText(row({ state: "cancelled" }))).toBe("No bill (cancelled)");
    expect(noBillText(row({ bill: { id, number: "INV-12", count: 1 } }))).toBeNull();
  });

  it("accepts only a uuid as the ?bill= deep link", () => {
    expect(billIdFromParam("6F1C2A3B-4D5E-4F60-8A7B-9C0D1E2F3A4B")).toBe("6F1C2A3B-4D5E-4F60-8A7B-9C0D1E2F3A4B");
    expect(billIdFromParam("../ops/tenants")).toBeNull();
    expect(billIdFromParam("")).toBeNull();
    expect(billIdFromParam(null)).toBeNull();
  });
});

describe("summary strip", () => {
  it("Paid (N orders) · Average bill · Usual time to pay · Usual kitchen time", () => {
    const tiles = summaryTiles({
      paid_total: "18450.00",
      paid_orders: 54,
      average_bill: "341.67",
      usual_minutes_to_paid: 24,
      usual_kitchen_minutes: 11.3,
      currency_code: "INR",
    });
    expect(tiles.map((t) => [t.label, t.value, t.hint])).toEqual([
      ["Paid", formatMoney("INR", "18450.00"), "54 orders"],
      ["Average bill", formatMoney("INR", "341.67"), undefined],
      ["Usual time to pay", "24 min", undefined],
      ["Usual kitchen time", "11 min", undefined],
    ]);
  });

  it("— when there is nothing to measure", () => {
    const tiles = summaryTiles({
      paid_total: "0.00",
      paid_orders: 1,
      average_bill: null,
      usual_minutes_to_paid: null,
      usual_kitchen_minutes: null,
      currency_code: "INR",
    });
    expect(tiles.map((t) => t.value).slice(1)).toEqual(["—", "—", "—"]);
    expect(tiles[0].hint).toBe("1 order");
    expect(summaryTiles(null).map((t) => t.value)).toEqual(["—", "—", "—", "—"]);
  });
});

describe("tabs and waiters", () => {
  it("?tab=open is Open now, anything else All orders; the href keeps other params", () => {
    expect(ordersTabFromSearch("?tab=open")).toBe("open");
    expect(ordersTabFromSearch("tab=all")).toBe("all");
    expect(ordersTabFromSearch("")).toBe("all");
    expect(ordersTabHref("open")).toBe("/admin/orders?tab=open");
    expect(ordersTabHref("all", "tab=open")).toBe("/admin/orders");
    expect(ordersTabHref("open", "x=1")).toBe("/admin/orders?x=1&tab=open");
  });

  it("waiter options leave out kitchen accounts", () => {
    expect(
      ordersWaiterOptions([
        { id: "a", username: "anu", role: "waiter", is_active: true },
        { id: "k", username: "cook", role: "kitchen", is_active: true },
        { id: "m", username: "", role: "manager", is_active: true },
      ]).map((u) => u.id),
    ).toEqual(["a"]);
  });
});
