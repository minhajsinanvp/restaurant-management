import { afterEach, describe, expect, it, vi } from "vitest";

import { HourlySalesChart, ItemInsights } from "@/components/admin/ReportInsights";
import {
  activeHours,
  bestByMoney,
  hourLabel,
  manyPlatesLittleMoney,
  notSelling,
  percentChange,
  periodDays,
  platesLabel,
  shareLabel,
  sharePct,
  type DayReport,
} from "@/lib/admin/dayReport";
import { formatMenuMoney } from "@/lib/money";

import { mount, type Mounted } from "./renderHelpers";
import { profitRowName, sortProfitRows, type ItemProfitRow } from "@/lib/admin/itemProfit";

describe("report comparisons", () => {
  it("percent change, none when the earlier period was zero", () => {
    expect(percentChange("1100", "1000")).toBe(10);
    expect(percentChange(900, 1000)).toBe(-10);
    expect(percentChange("333", "1000")).toBe(-66.7);
    expect(percentChange(50, 0)).toBeNull();
  });

  it("hour labels and the busy part of the day", () => {
    expect(hourLabel(0)).toBe("12 am");
    expect(hourLabel(9)).toBe("9 am");
    expect(hourLabel(12)).toBe("12 pm");
    expect(hourLabel(23)).toBe("11 pm");
    const rows = Array.from({ length: 24 }, (_, h) => ({ hour: h, bills: h >= 11 && h <= 22 && h !== 15 ? 2 : 0, sales: "0" }));
    const shown = activeHours(rows);
    expect(shown[0].hour).toBe(11);
    expect(shown[shown.length - 1].hour).toBe(22);
    expect(shown).toHaveLength(12); // 3 pm stays, with 0 bills
    expect(activeHours(rows.map((r) => ({ ...r, bills: 0 })))).toHaveLength(24);
  });

  it("a short day still shows at least 6 hours, inside 12 am – 11 pm", () => {
    const day = (busy: number[]) =>
      Array.from({ length: 24 }, (_, h) => ({ hour: h, bills: busy.includes(h) ? 1 : 0, sales: "0" }));
    const hours = (busy: number[]) => activeHours(day(busy)).map((r) => r.hour);
    expect(hours([16, 17])).toEqual([14, 15, 16, 17, 18, 19]); // Mazak, 2026-10-30: 4 pm and 5 pm
    expect(hours([23])).toEqual([18, 19, 20, 21, 22, 23]);
    expect(hours([0])).toEqual([0, 1, 2, 3, 4, 5]);
    expect(hours([9, 10, 11, 12, 13, 14, 15])).toHaveLength(7);
  });

  it("follows the server's business-day order: 11 pm and 12:30 am sit side by side", () => {
    // business-day.md: rows come 5 am → 4 am for a 5 am day end.
    const order = Array.from({ length: 24 }, (_, i) => (5 + i) % 24);
    const rows = order.map((h) => ({ hour: h, bills: [21, 23, 0].includes(h) ? 1 : 0, sales: "0" }));
    expect(activeHours(rows).map((r) => r.hour)).toEqual([20, 21, 22, 23, 0, 1]);
  });
});

describe("HourlySalesChart", () => {
  let view: Mounted | null = null;
  afterEach(() => {
    view?.unmount();
    view = null;
    vi.restoreAllMocks();
  });
  const day = Array.from({ length: 24 }, (_, h) => ({
    hour: h,
    bills: h === 16 ? 2 : h === 17 ? 1 : 0,
    sales: h === 16 ? "1460.00" : h === 17 ? "1160.00" : "0.00",
  }));

  it("fills the panel at its real size: never zoomed, slim bars, 6 hours", () => {
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(1600);
    view = mount(HourlySalesChart, { rows: day, currency: "INR" });
    const svg = view.container.querySelector("svg")!;
    expect(svg.getAttribute("width")).toBe("1600");
    expect(svg.getAttribute("height")).toBe("180");
    expect(svg.getAttribute("viewBox")).toBe("0 0 1600 180"); // 1 unit = 1 px, so 11 px text stays 11 px
    const labels = Array.from(svg.querySelectorAll("text.hourly__tick")).map((t) => t.textContent);
    expect(labels.slice(3)).toEqual(["2pm", "3pm", "4pm", "5pm", "6pm", "7pm"]);
    expect(svg.querySelectorAll("path.hourly__bar")).toHaveLength(2);
  });

  it("a narrow panel keeps a readable minimum and scrolls sideways", () => {
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(300);
    const full = day.map((r) => ({ ...r, bills: 1, sales: "100.00" }));
    view = mount(HourlySalesChart, { rows: full, currency: "INR" });
    const svg = view.container.querySelector("svg")!;
    expect(svg.getAttribute("width")).toBe(String(56 + 24 * 28 + 8));
    expect(svg.querySelectorAll("text.hourly__tick")).toHaveLength(3 + 12); // every other hour
  });
});

describe("profit per item", () => {
  const row = (over: Partial<ItemProfitRow>): ItemProfitRow => ({
    menu_item_id: "m",
    variant_id: null,
    name: "Item",
    variant_name: "",
    quantity: "1",
    revenue: "100",
    unit_cost: "40",
    cost: "40",
    profit: "60",
    margin_pct: "60.0",
    cost_status: "ok",
    missing_costs: [],
    ...over,
  });

  it("uncostable rows go last when sorting by profit or margin", () => {
    const rows = [
      row({ name: "A", profit: "10", margin_pct: "50.0" }),
      row({ name: "B", profit: null, margin_pct: null, cost_status: "no_recipe", revenue: "900" }),
      row({ name: "C", profit: "80", margin_pct: "20.0" }),
    ];
    expect(sortProfitRows(rows, "profit").map((r) => r.name)).toEqual(["C", "A", "B"]);
    expect(sortProfitRows(rows, "margin").map((r) => r.name)).toEqual(["A", "C", "B"]);
    expect(sortProfitRows(rows, "revenue").map((r) => r.name)).toEqual(["B", "A", "C"]);
  });

  it("names a size", () => {
    expect(profitRowName({ name: "Alfaham", variant_name: "Quarter" })).toBe("Alfaham · Quarter");
    expect(profitRowName({ name: "Khubus", variant_name: "" })).toBe("Khubus");
  });
});

// The Mazak shop's day the owner showed (2026-10-29): sizes are their own rows.
const item = (name: string, quantity: number, revenue: number) => ({
  name,
  quantity: quantity.toFixed(3),
  revenue: revenue.toFixed(2),
});
const BY_PLATES = [
  item("Chicken madhooth (Quarter)", 7, 1190),
  item("Lime juice", 5, 125),
  item("Water bottle 1 L", 4, 80),
  item("Chicken mandhi (Quarter)", 3, 480),
  item("Mint lime", 3, 105),
  item("Chicken madhooth (Full)", 2, 1280),
  item("Chicken madhooth (Half)", 2, 660),
  item("Peri peri alfaham (Half)", 1, 300),
  item("Alfaham (Half)", 1, 270),
  item("Alfaham (Quarter)", 1, 140),
];
const slowRow = (name: string, quantity: number, revenue: number) => ({ menu_item_id: name, ...item(name, quantity, revenue) });
const MAZAK = {
  date: "2026-10-29",
  date_from: "2026-10-29",
  date_to: "2026-10-29",
  timezone: "Asia/Kolkata",
  currency_code: "INR",
  branch: null,
  branch_scope: "all",
  closed_invoices: 11,
  sales_total: "4645.00",
  top_items: BY_PLATES,
  top_items_by_revenue: [...BY_PLATES].sort((a, b) => Number(b.revenue) - Number(a.revenue)),
  items_sold: { quantity: "30.000", revenue: "4645.00" },
  unsold_items_count: 7,
  slow_items: [
    ...["Alfaham mandhi", "Kanthari alfaham", "Kanthari alfaham mandhi", "Khubus", "Mandhi rice", "Pepsi", "Peri peri alfaham mandhi"].map(
      (n) => slowRow(n, 0, 0),
    ),
    slowRow("Peri peri alfaham", 1, 300),
    slowRow("Sulaimani tea", 1, 15),
    slowRow("Alfaham", 2, 410),
  ],
} as unknown as DayReport;

describe("item cards helpers", () => {
  it("shares, labels and the period length", () => {
    expect(shareLabel(sharePct("1280", "4645"))).toBe("28%");
    expect(shareLabel(sharePct("15", "4645"))).toBe("<1%");
    expect(shareLabel(sharePct("0", "4645"))).toBe("0%");
    expect(sharePct("10", "0")).toBeNull();
    expect(shareLabel(null)).toBe("");
    expect(platesLabel("1.000")).toBe("1 plate");
    expect(platesLabel("7.000")).toBe("7 plates");
    expect(platesLabel("1.500")).toBe("1.5 plates");
    expect(periodDays(MAZAK)).toBe(1);
    expect(periodDays({ date_from: "2026-10-23", date_to: "2026-10-29" })).toBe(7);
  });

  it("best sellers by money, also on an older API without the list", () => {
    expect(bestByMoney(MAZAK)[0].name).toBe("Chicken madhooth (Full)");
    const older = { ...MAZAK, top_items_by_revenue: undefined };
    expect(bestByMoney(older).map((r) => r.name).slice(0, 3)).toEqual([
      "Chicken madhooth (Full)",
      "Chicken madhooth (Quarter)",
      "Chicken madhooth (Half)",
    ]);
  });

  it("many plates, little money: cheap rows with twice the share of plates", () => {
    const many = manyPlatesLittleMoney(MAZAK);
    expect(many?.items.map((r) => r.name)).toEqual(["Lime juice", "Water bottle 1 L", "Mint lime"]);
    expect(many?.plates).toBe(12);
    expect(many?.revenue).toBe("310.00");
    expect(Math.round(many?.platesPct ?? 0)).toBe(40);
    expect(Math.round(many?.moneyPct ?? 0)).toBe(7);
    expect(manyPlatesLittleMoney({ ...MAZAK, items_sold: undefined })).toBeNull();
    expect(manyPlatesLittleMoney({ ...MAZAK, top_items: BY_PLATES.slice(3, 4) })).toBeNull();
  });

  it("not selling: full count past the listed names, low sellers apart", () => {
    const slow = notSelling(MAZAK);
    expect(slow.count).toBe(7);
    expect(slow.names).toHaveLength(7);
    expect(slow.more).toBe(0);
    expect(slow.low.map((r) => r.name)).toEqual(["Peri peri alfaham", "Sulaimani tea", "Alfaham"]);
    expect(notSelling({ ...MAZAK, unsold_items_count: 12 }).more).toBe(5);
  });
});

describe("ItemInsights", () => {
  let view: Mounted | null = null;
  afterEach(() => {
    view?.unmount();
    view = null;
  });
  const inr = (amount: string) => formatMenuMoney(amount, "INR");

  it("fact cards, best sellers by money as bars, and slow items", () => {
    view = mount(ItemInsights, { report: MAZAK });
    const c = view.container;
    const facts = Array.from(c.querySelectorAll(".rpt-fact")).map((f) => f.textContent);
    expect(facts).toEqual([
      `Star dishChicken madhooth (Full)${inr("1280.00")} · 28% of your sales2 plates · most ordered: Chicken madhooth (Quarter), 7 plates`,
      `Many plates, little moneyLime juice, Water bottle 1 L, Mint lime12 of 30 plates, only ${inr("310.00")} (7%)Ordered often, but they bring little money.`,
      "Not selling7 items sold nothingAlfaham mandhi, Kanthari alfaham, Kanthari alfaham mandhi and 4 moreFull list in Slow items.",
    ]);

    const bars = Array.from(c.querySelectorAll(".rpt-bars li"));
    expect(bars).toHaveLength(10);
    expect(bars[0].querySelector(".rpt-bars__name")?.textContent).toBe("Chicken madhooth (Full)2 plates");
    expect(bars[0].querySelector(".rpt-bars__money")?.textContent).toBe(inr("1280.00"));
    expect(bars[0].querySelector(".rpt-bars__pct")?.textContent).toBe("28%");
    expect((bars[0].querySelector(".rpt-fill") as HTMLElement).style.width).toBe("100%");
    expect(bars[0].querySelector(".rpt-fill.is-top")).not.toBeNull();
    expect(bars[1].querySelector(".rpt-fill.is-top")).toBeNull();
    expect(bars[9].querySelector(".rpt-bars__name")?.textContent).toBe("Water bottle 1 L4 plates");

    const chips = Array.from(c.querySelectorAll(".rpt-chips li")).map((li) => li.textContent);
    expect(chips).toHaveLength(7);
    expect(chips[5]).toBe("Pepsi");
    expect(c.textContent).toContain("Sold nothing (7)");
    const low = Array.from(c.querySelectorAll(".rpt-low li")).map((li) => li.textContent);
    expect(low).toEqual([
      `Peri peri alfaham1 plate · ${inr("300.00")}`,
      `Sulaimani tea1 plate · ${inr("15.00")}`,
      `Alfaham2 plates · ${inr("410.00")}`,
    ]);
    expect(c.textContent).toContain("One day is short. Check Last 7 days before taking an item off the menu.");
    expect(c.querySelector("table")).toBeNull();
  });

  it("a quiet period: no sales, everything unsold, and no slow list on an older API", () => {
    const empty = {
      ...MAZAK,
      top_items: [],
      top_items_by_revenue: [],
      items_sold: { quantity: "0.000", revenue: "0.00" },
      unsold_items_count: 3,
      slow_items: ["Appam", "Chai", "Dosa"].map((n) => slowRow(n, 0, 0)),
      date_from: "2026-10-01",
    } as DayReport;
    view = mount(ItemInsights, { report: empty });
    let c = view.container;
    expect(Array.from(c.querySelectorAll(".rpt-fact .rpt-kicker")).map((k) => k.textContent)).toEqual(["Not selling"]);
    expect(c.textContent).toContain("No closed sales in this period.");
    expect(c.textContent).not.toContain("is short");
    view.unmount();

    view = mount(ItemInsights, { report: { ...MAZAK, slow_items: undefined, unsold_items_count: undefined } });
    c = view.container;
    expect(c.textContent).not.toContain("Slow items");
    expect(c.textContent).not.toContain("Not selling");
    expect(c.querySelectorAll(".rpt-bars li")).toHaveLength(10);
  });

  it("every item sold", () => {
    view = mount(ItemInsights, {
      report: { ...MAZAK, unsold_items_count: 0, slow_items: [slowRow("Sulaimani tea", 1, 15)] },
    });
    const c = view.container;
    expect(c.textContent).toContain("Every item soldSlowest: Sulaimani tea, 1 plate");
    expect(c.textContent).toContain("Every item on the menu sold at least once.");
    expect(c.querySelector(".rpt-fact.is-warn")).toBeNull();
  });
});
