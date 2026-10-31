// Promote an item (docs/v2/types/promote-item.md): the shared rule, the time labels, the POS
// poll merge and switch, the sheet's switch and the report's helpers.
import { act, createElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PromotedItemsPanel } from "@/components/admin/PromotedItemsPanel";
import { AddItemSheet, SINGLE_QTY_KEY, type SheetPromote } from "@/components/pos/AddItemSheet";
import {
  hasPromotions,
  promotedEndNote,
  promotedTimes,
  staffQtyText,
  type PromotedReport,
  type PromotedReportItem,
} from "@/lib/admin/promotedReport";
import { formatDateTime, formatTime } from "@/lib/datetime";
import {
  applyPromotion,
  dayEndLabel,
  isPromoted,
  isPromotionOn,
  pendingPromotion,
  promoteNote,
  promotePath,
  promoteSwitchHint,
  promotionMap,
  promotionSinceLine,
  promotionTimes,
  type Promotion,
} from "@/lib/menuPromotion";
import {
  effectivePromotion,
  mergePromotedPoll,
  resetPromotedItems,
  usePromotedItems,
  withLocalPromotion,
  type PromotedState,
} from "@/lib/pos/promoted";
import type { MenuItem } from "@/lib/pos/types";

import { click, flush, key, mount, type Mounted } from "./renderHelpers";

Object.defineProperty(HTMLElement.prototype, "getClientRects", {
  configurable: true,
  value() {
    return [{ width: 1, height: 1 }];
  },
});

const NOW = Date.parse("2026-10-31T09:40:00Z"); // 3:10 pm in Kolkata

function promo(id: string, startedAt = "2026-10-31T09:40:00Z", endsAt = "2026-10-31T23:30:00Z"): Promotion {
  return { id, started_at: startedAt, ends_at: endsAt, started_by: { id: "u9", username: "Ramesh", role: "manager" } };
}

const fish = promo("p1");

function item(id: string, extra: Partial<MenuItem> = {}): MenuItem {
  return { id, name: `Dish ${id}`, category_name: "Curries", base_price: "150.00", variants: [], ...extra } as unknown as MenuItem;
}

let mounted: Mounted[] = [];
afterEach(() => {
  for (const m of mounted) m.unmount();
  mounted = [];
  document.body.innerHTML = "";
});

describe("isPromoted (promote-item.md § Web POS)", () => {
  it("is on only while ends_at is ahead of the device clock", () => {
    expect(isPromotionOn(fish, NOW)).toBe(true);
    expect(isPromotionOn(fish, Date.parse(fish.ends_at))).toBe(false);
    expect(isPromotionOn(null, NOW)).toBe(false);
    expect(isPromotionOn(undefined, NOW)).toBe(false);
    expect(isPromotionOn({ ends_at: "not a date" }, NOW)).toBe(false);
  });

  it("Not available wins; a missing flag (older menu) is available", () => {
    expect(isPromoted({ promotion: fish, is_available: true }, NOW)).toBe(true);
    expect(isPromoted({ promotion: fish }, NOW)).toBe(true);
    expect(isPromoted({ promotion: fish, is_available: false }, NOW)).toBe(false);
    expect(isPromoted({ promotion: null, is_available: true }, NOW)).toBe(false);
    expect(isPromoted({ is_available: true }, NOW)).toBe(false);
    // A menu cached past the day end stops showing it.
    expect(isPromoted({ promotion: fish }, Date.parse("2026-11-01T00:00:00Z"))).toBe(false);
  });

  it("a switch-on being saved counts as on, with no times to show", () => {
    const p = pendingPromotion(NOW);
    expect(p.id).toBe("");
    expect(isPromotionOn(p, NOW)).toBe(true);
    expect(isPromotionOn(p, NOW + 2 * 3_600_000)).toBe(false);
  });

  it("builds the promote path and copies items without touching the others", () => {
    expect(promotePath("a b")).toBe("/catalog/items/a%20b/promote/");
    const menu = [item("a"), item("b", { promotion: fish })];
    const next = applyPromotion(menu, "a", fish);
    expect(next[0].promotion).toBe(fish);
    expect(next[1]).toBe(menu[1]);
    expect(menu[0].promotion).toBeUndefined();
    expect(applyPromotion(next, "b", fish)[1]).toBe(next[1]);
    expect(applyPromotion(next, "b", null)[1].promotion).toBeNull();
  });
});

describe("time labels", () => {
  it("uses the shop's 12-hour clock for since / ends", () => {
    const t = promotionTimes(fish);
    expect(t).toEqual({ since: formatTime(fish.started_at), ends: formatTime(fish.ends_at) });
    expect(promotionSinceLine(fish)).toBe(`Since ${t.since} · ends ${t.ends}`);
  });

  it("day end is 5:00 in the morning, whatever the device timezone", () => {
    expect(dayEndLabel()).toMatch(/^5:00\s?am$/i);
  });

  it("says what waiters see under the sheet switch", () => {
    const t = promotionTimes(fish);
    expect(promoteSwitchHint(true, fish)).toBe(
      `Waiters see PROMOTED on it · since ${t.since} · ends by itself at ${t.ends}`,
    );
    expect(promoteSwitchHint(false, null)).toBe(`Waiters will see PROMOTED on it until the day ends (${dayEndLabel()}).`);
    // Switching on: the server's times aren't back yet.
    expect(promoteSwitchHint(true, null)).toBe(`Waiters see PROMOTED on it · ends by itself at ${dayEndLabel()}`);
  });

  it("writes the Admin status line", () => {
    expect(promoteNote("Fish curry", fish)).toBe(`Fish curry is promoted until ${formatTime(fish.ends_at)}.`);
    expect(promoteNote("Fish curry", null)).toBe("Fish curry is no longer promoted.");
  });
});

describe("POS poll merge", () => {
  const empty: PromotedState = { polled: null, local: new Map() };

  it("uses the menu's promotion until a poll answered, then the poll's", () => {
    const withMenu = item("a", { promotion: fish });
    expect(effectivePromotion(withMenu, empty)).toBe(fish);
    const polled = mergePromotedPoll(empty, [{ menu_item_id: "b", promotion: promo("p2") }], NOW);
    expect(effectivePromotion(withMenu, polled)).toBeNull(); // switched off elsewhere
    expect(effectivePromotion(item("b"), polled)?.id).toBe("p2");
  });

  it("keeps a switch made on this device after the poll was asked, drops older ones", () => {
    let state = withLocalPromotion(empty, "a", { promotion: fish, at: NOW + 10 });
    state = withLocalPromotion(state, "b", { promotion: null, at: NOW - 10 });
    const merged = mergePromotedPoll(state, [{ menu_item_id: "b", promotion: promo("p2") }], NOW);
    // a: switched on after the poll was asked (the answer may not have it yet).
    expect(effectivePromotion(item("a"), merged)).toBe(fish);
    // b: the switch is older than the poll, so the poll's answer counts.
    expect(effectivePromotion(item("b"), merged)?.id).toBe("p2");
    expect([...merged.local.keys()]).toEqual(["a"]);
    // Dropping a switch goes back to the poll's answer.
    expect(effectivePromotion(item("a"), withLocalPromotion(merged, "a", undefined))).toBeNull();
  });

  it("ignores rows with no item or promotion", () => {
    const rows = [
      { menu_item_id: "a", promotion: fish },
      { menu_item_id: "", promotion: fish },
      { menu_item_id: "c", promotion: null as unknown as Promotion },
    ];
    expect([...promotionMap(rows).keys()]).toEqual(["a"]);
  });
});

describe("usePromotedItems", () => {
  let seen: ReturnType<typeof usePromotedItems>[] = [];
  let promotedRows: { menu_item_id: string; promotion: Promotion }[] = [];
  let promoteAnswer: { status: number; body: unknown } = { status: 200, body: null };
  let calls: { path: string; body: unknown }[] = [];

  const ends = new Date(Date.now() + 3 * 3_600_000).toISOString();
  const MENU = [item("a"), item("b", { is_available: false }), item("c", { promotion: promo("old", undefined, ends) })];

  function Probe({ menu }: { menu: MenuItem[] }) {
    seen.push(usePromotedItems(menu, true));
    return createElement("span");
  }

  beforeEach(() => {
    resetPromotedItems();
    localStorage.clear();
    localStorage.setItem("meelmate.pos.tenant_slug", "mazak");
    localStorage.setItem("meelmate.pos.token", "tok1");
    localStorage.setItem("meelmate.pos.user", JSON.stringify({ id: "u1", email: "u@x", role: "manager" }));
    seen = [];
    calls = [];
    promotedRows = [
      { menu_item_id: "a", promotion: promo("pa", undefined, ends) },
      { menu_item_id: "b", promotion: promo("pb", undefined, ends) },
    ];
    promoteAnswer = { status: 200, body: { menu_item_id: "c", promotion: null } };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        const path = url.replace(/^.*\/api\/v1/, "");
        calls.push({ path, body: init?.body ? JSON.parse(String(init.body)) : null });
        if (path === "/catalog/items/promoted/") {
          return new Response(JSON.stringify({ ok: true, data: promotedRows }), { status: 200 });
        }
        if (promoteAnswer.status !== 200) {
          return new Response(
            JSON.stringify({ ok: false, error: { code: "role_forbidden", message: "Only owners and managers." }, meta: { request_id: "r-1" } }),
            { status: promoteAnswer.status },
          );
        }
        return new Response(JSON.stringify({ ok: true, data: promoteAnswer.body }), { status: 200 });
      }),
    );
  });

  afterEach(() => resetPromotedItems());

  it("polls on mount; the answer overrides the menu, not-available items stay out", async () => {
    mounted.push(mount(Probe, { menu: MENU }));
    // Before the answer: the menu's own promotion.
    expect(seen[0].promotedItems.map((m) => m.id)).toEqual(["c"]);
    await vi.waitFor(async () => {
      await flush();
      expect(seen.at(-1)?.promotedItems.map((m) => m.id)).toEqual(["a"]);
    });
    expect(calls.filter((c) => c.path === "/catalog/items/promoted/")).toHaveLength(1);
    const last = seen.at(-1)!;
    expect(last.promotionOf(MENU[1])?.id).toBe("pb"); // on, but hidden while not available
    expect(last.promotedIds.has("b")).toBe(false);
    expect(last.promotionOf(MENU[2])).toBeNull(); // switched off since the menu loaded
  });

  it("a manager's switch shows at once, then the server's answer", async () => {
    mounted.push(mount(Probe, { menu: MENU }));
    await vi.waitFor(async () => {
      await flush();
      expect(seen.at(-1)?.promotedIds.has("a")).toBe(true);
    });
    promoteAnswer = { status: 200, body: { menu_item_id: "a", promotion: null } };
    let result: Promise<string | null> | null = null;
    act(() => {
      result = seen.at(-1)!.setPromoted("a", false);
    });
    expect(seen.at(-1)?.promotedIds.has("a")).toBe(false); // optimistic
    await act(async () => {
      expect(await result).toBeNull();
    });
    expect(calls.at(-1)).toEqual({ path: "/catalog/items/a/promote/", body: { promoted: false } });
    expect(seen.at(-1)?.promotedIds.has("a")).toBe(false);
  });

  it("rolls back and gives the error (with the ref) when the server refuses", async () => {
    mounted.push(mount(Probe, { menu: MENU }));
    await vi.waitFor(async () => {
      await flush();
      expect(seen.at(-1)?.promotedIds.has("a")).toBe(true);
    });
    promoteAnswer = { status: 403, body: null };
    let result: Promise<string | null> | null = null;
    act(() => {
      result = seen.at(-1)!.setPromoted("a", false);
    });
    expect(seen.at(-1)?.promotedIds.has("a")).toBe(false);
    let message: string | null = null;
    await act(async () => {
      message = await result;
    });
    expect(message).toMatch(/permission/i);
    expect(message).toContain("r-1");
    expect(seen.at(-1)?.promotedIds.has("a")).toBe(true);
  });

  it("keeps the last answer when a poll fails", async () => {
    mounted.push(mount(Probe, { menu: MENU }));
    await vi.waitFor(async () => {
      await flush();
      expect(seen.at(-1)?.promotedIds.has("a")).toBe(true);
    });
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("offline"))));
    // The next screen starts from the kept answer.
    mounted.push(mount(Probe, { menu: MENU }));
    await flush();
    expect(seen.at(-1)?.promotedIds.has("a")).toBe(true);
  });
});

describe("AddItemSheet Promote this item switch", () => {
  const dish = item("m1", { name: "Fish curry" });

  function renderSheet(promote: SheetPromote | null) {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    mounted.push(
      mount(AddItemSheet, {
        item: dish,
        qtys: { [SINGLE_QTY_KEY]: 1 },
        busy: false,
        money: (v: string | number | null | undefined) => String(v),
        promote,
        onSetQty: vi.fn(),
        onConfirm,
        onCancel,
      }),
    );
    return { onConfirm, onCancel };
  }

  const toggle = () => document.querySelector<HTMLInputElement>('input[role="switch"]');

  it("is not there for cashiers and waiters", () => {
    renderSheet(null);
    expect(toggle()).toBeNull();
    expect(document.body.textContent).not.toContain("Promote this item");
  });

  it("switches without adding or closing; Enter on it does not add", async () => {
    const onChange = vi.fn(async () => null);
    const { onConfirm, onCancel } = renderSheet({ promotion: null, onChange });
    const sw = toggle()!;
    expect(sw.checked).toBe(false);
    expect(document.querySelector(".add-sheet-promo")?.textContent).toContain(
      `Waiters will see PROMOTED on it until the day ends (${dayEndLabel()}).`,
    );
    click(sw);
    await flush();
    expect(onChange).toHaveBeenCalledWith(true);
    sw.focus();
    key(sw, "Enter");
    expect(onConfirm).not.toHaveBeenCalled();
    expect(onCancel).not.toHaveBeenCalled();
  });

  it("shows since / ends when on, and the error when the save fails", async () => {
    const on = promo("p1", "2026-10-31T09:40:00Z", new Date(Date.now() + 3_600_000).toISOString());
    const onChange = vi.fn(async () => "You don't have permission for this action. (Ref: r-1)");
    renderSheet({ promotion: on, onChange });
    const sw = toggle()!;
    expect(sw.checked).toBe(true);
    expect(document.getElementById(sw.getAttribute("aria-describedby") ?? "")?.textContent).toBe(
      promoteSwitchHint(true, on),
    );
    click(sw);
    await flush();
    expect(onChange).toHaveBeenCalledWith(false);
    expect(document.querySelector(".add-sheet-promo [role=alert]")?.textContent).toContain("Ref: r-1");
  });
});

describe("Reports → Promoted items", () => {
  const anu = { id: "u1", username: "Anu", role: "waiter" };
  const rahul = { id: "u2", username: "Rahul", role: "waiter" };
  const report = (extra: Partial<PromotedReport> = {}): PromotedReport => ({
    date_from: "2026-10-31",
    date_to: "2026-10-31",
    timezone: "Asia/Kolkata",
    branch: null,
    branch_scope: "all",
    items: [],
    by_staff: [],
    total_quantity: "0.000",
    ...extra,
  });
  const fishRow: PromotedReportItem = {
    promotion_id: "p1",
    menu_item_id: "m1",
    name: "Fish curry",
    started_at: "2026-10-31T09:40:00Z",
    ended_at: null,
    end_reason: "",
    started_by: null,
    stopped_by: null,
    quantity: "9.000",
    by_staff: [
      { user: anu, quantity: "5.000" },
      { user: rahul, quantity: "3.000" },
      { user: null, quantity: "1.000" },
    ],
  };
  const beefRow: PromotedReportItem = {
    ...fishRow,
    promotion_id: "p2",
    name: "Beef fry",
    started_at: "2026-10-31T12:30:00Z",
    ended_at: "2026-10-31T16:10:00Z",
    end_reason: "stopped",
    stopped_by: { id: "u9", username: "Ramesh", role: "manager" },
    quantity: "4.500",
    by_staff: [{ user: anu, quantity: "2.500" }],
  };

  it("shows times only on one day, the date on a range or an earlier start", () => {
    const zone = { timeZone: "Asia/Kolkata" };
    expect(promotedTimes(fishRow, report())).toEqual({ start: formatTime(fishRow.started_at, "—", zone), end: null, on: true });
    expect(promotedTimes(beefRow, report())).toEqual({
      start: formatTime(beefRow.started_at, "—", zone),
      end: formatTime(beefRow.ended_at, "—", zone),
      on: false,
    });
    const range = promotedTimes(fishRow, report({ date_from: "2026-10-30" }));
    expect(range.start).toBe(formatDateTime(fishRow.started_at, "—", { year: undefined, ...zone }));
    // Started the evening before the report's day (ended at 5 am).
    const lastNight = { ...fishRow, started_at: "2026-10-30T14:00:00Z", ended_at: "2026-10-30T23:30:00Z" };
    expect(promotedTimes(lastNight, report()).start).toBe(
      formatDateTime(lastNight.started_at, "—", { year: undefined, ...zone }),
    );
  });

  it("says who stopped it or that it ended by itself", () => {
    expect(promotedEndNote(beefRow)).toBe("stopped by Ramesh (manager)");
    expect(promotedEndNote({ end_reason: "stopped", stopped_by: null })).toBe("stopped");
    expect(promotedEndNote({ end_reason: "day_end", stopped_by: null })).toBe("ended at day end");
    expect(promotedEndNote({ end_reason: "removed", stopped_by: anu })).toBe("ended: item removed from the menu");
    expect(promotedEndNote(fishRow)).toBeNull();
  });

  it("lists plates by person, whole numbers without .000", () => {
    expect(staffQtyText(fishRow.by_staff)).toBe("Anu 5 · Rahul 3 · Not recorded 1");
    expect(staffQtyText(beefRow.by_staff)).toBe("Anu 2.5");
    expect(hasPromotions(report())).toBe(false);
    expect(hasPromotions(null)).toBe(false);
    expect(hasPromotions(report({ items: [fishRow] }))).toBe(true);
  });

  it("is hidden with no promotions, else the table and the most-plates line", () => {
    mounted.push(mount(PromotedItemsPanel, { report: report(), error: null }));
    expect(document.querySelector("#promoted-items-title")).toBeNull();
    mounted.pop()?.unmount();

    mounted.push(
      mount(PromotedItemsPanel, {
        report: report({
          items: [fishRow, beefRow],
          by_staff: [
            { user: anu, quantity: "7.500" },
            { user: rahul, quantity: "3.000" },
          ],
        }),
        error: null,
      }),
    );
    const rows = [...document.querySelectorAll(".promo-rpt__table tbody tr")].map((tr) =>
      [...tr.querySelectorAll("td")].map((td) => td.textContent),
    );
    expect(rows[0][0]).toBe("Fish curry");
    expect(rows[0][1]).toMatch(/→ nowON$/);
    expect(rows[0][2]).toBe("9");
    expect(rows[0][3]).toBe("Anu 5 · Rahul 3 · Not recorded 1");
    expect(rows[1][1]).toContain("stopped by Ramesh (manager)");
    expect(rows[1][2]).toBe("4.5");
    expect(document.querySelector(".promo-rpt__best")?.textContent).toBe("Most promoted plates: Anu, 7.5 · Rahul 3");
  });
});
