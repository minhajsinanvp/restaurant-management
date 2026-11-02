import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { OpsShopPrinters } from "@/components/admin/OpsShopPrinters";
import type { OpsShop } from "@/lib/admin/opsShops";
import type { PrinterMap, PrinterMapRow } from "@/lib/printing";

import { click, flush, mount, type Mounted } from "./renderHelpers";

Object.defineProperty(HTMLElement.prototype, "getClientRects", {
  configurable: true,
  value() {
    return [{ width: 1, height: 1 }];
  },
});

type Call = { url: string; method: string; body: unknown };

const shop: OpsShop = {
  id: "t1",
  slug: "democafe",
  name: "Demo Cafe",
  status: "active",
  owner_email: null,
  owner_username: "owner",
  days_left: null,
  trial_ends_at: null,
  created_at: "2026-10-01T00:00:00Z",
  features: ["hardware.print"],
};

const printer = (over: Partial<PrinterMapRow>): PrinterMapRow => ({
  id: "p1",
  agent_id: "counter-pc",
  device_label: "",
  transport: "usb",
  os_name: "windows",
  agent_version: "0.7.0",
  is_online: true,
  printer_status: "online",
  printer_online: true,
  printer_error: "",
  last_seen: "2026-10-18T07:00:00Z",
  last_poll_at: null,
  meta: {},
  branch_id: "main",
  mode: "set",
  bills: false,
  kot: false,
  cash_drawer: false,
  drawer_pin: 0,
  section_ids: [],
  supplier: false,
  supplier_tables: null,
  supplier_takeaway: true,
  supports_routing: true,
  paper_mm: null,
  reported_paper_mm: null,
  supports_paper: false, // 0.7.0
  ...over,
});

function printerMap(over: Partial<PrinterMap> = {}): PrinterMap {
  return {
    managed: true,
    print_job_timeout_seconds: 15,
    receipt_paper_mm: 80,
    branches: [{ id: "main", name: "Main", is_default: true }],
    categories: [{ id: "c-juice", name: "Fresh juice", print_station: "juice" }],
    sections: [{ id: "s-juice", branch_id: "main", code: "juice", name: "Juice counter", category_ids: ["c-juice"] }],
    printers: [
      printer({ id: "p1", agent_id: "counter-pc", bills: true, cash_drawer: true }),
      printer({ id: "p2", agent_id: "kitchen-pc", transport: "network", kot: true }),
      printer({ id: "p3", agent_id: "macbookair", is_online: false, mode: "nothing" }),
    ],
    ...over,
  };
}

const COPIES = { copies: { bill: 1, kot: 1, credit_note: 1, z_report: 1, pre_bill: 1 }, custom: false };

function json(status: number, body: unknown) {
  return Promise.resolve(
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
}

let mounted: Mounted | null = null;
let calls: Call[] = [];

function mockFetch(handler: (call: Call) => Promise<Response> | null) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init: RequestInit = {}) => {
      const call: Call = {
        url,
        method: init.method || "GET",
        body: init.body ? JSON.parse(String(init.body)) : undefined,
      };
      calls.push(call);
      const handled = handler(call);
      if (handled) return handled;
      if (call.url.includes("/print-copies/")) return json(200, { ok: true, data: COPIES });
      return json(404, { ok: false, data: null, error: { code: "not_found", message: "Not found" } });
    }),
  );
}

async function settle() {
  for (let i = 0; i < 6; i += 1) await flush();
}

function card(name: string): HTMLElement {
  const heading = [...document.querySelectorAll("h3")].find((h) => h.textContent?.includes(name));
  const li = heading?.closest("li");
  if (!li) throw new Error(`no card ${name}`);
  return li as HTMLElement;
}

function tickBox(cardEl: HTMLElement, title: string): HTMLInputElement {
  const label = [...cardEl.querySelectorAll(".printer-map-tick-title")].find((t) => t.textContent === title);
  const input = label?.closest("label")?.querySelector("input");
  if (!input) throw new Error(`no tick ${title}`);
  return input as HTMLInputElement;
}

function paperSelect(cardEl: HTMLElement): HTMLSelectElement {
  const select = cardEl.querySelector('select[id$="-paper"]');
  if (!select) throw new Error("no paper select");
  return select as HTMLSelectElement;
}

function choose(select: HTMLSelectElement, value: string) {
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")!.set!.call(select, value);
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

function buttonByLabel(label: string, index = 0): HTMLButtonElement {
  const btn = [...document.querySelectorAll("button")].filter((b) => b.getAttribute("aria-label") === label)[index];
  if (!btn) throw new Error(`no button ${label}`);
  return btn as HTMLButtonElement;
}

beforeEach(() => {
  localStorage.setItem("meelmate.ops.token", "ops-t0ken");
});

afterEach(() => {
  mounted?.unmount();
  mounted = null;
  document.body.innerHTML = "";
  localStorage.clear();
  vi.unstubAllGlobals();
});

describe("OpsShopPrinters (superadmin printer map)", () => {
  it("shows a card per printer with its ticks, and Delete only on offline printers", async () => {
    mockFetch((call) => (call.url.endsWith("/printer-map/") ? json(200, { ok: true, data: printerMap() }) : null));
    mounted = mount(OpsShopPrinters, { shop, busy: false, onTurnOnPrinters: vi.fn() });
    await settle();

    expect(calls.some((c) => c.url.endsWith("/api/v1/ops/tenants/t1/printer-map/"))).toBe(true);
    const counter = card("counter-pc");
    expect(tickBox(counter, "Bills").checked).toBe(true);
    expect(tickBox(counter, "Cash drawer").checked).toBe(true);
    expect(tickBox(counter, "KOT").checked).toBe(false);
    expect(tickBox(counter, "KOT: Juice counter").checked).toBe(false);
    expect(counter.textContent).toContain("USB");
    expect(card("kitchen-pc").textContent).toContain("LAN");
    // Hint is the checkbox's description.
    const bills = tickBox(counter, "Bills");
    expect(document.getElementById(bills.getAttribute("aria-describedby")!)?.textContent).toContain("Z report");

    expect(counter.querySelector('button[aria-label="Delete counter-pc"]')).toBeNull();
    expect(card("macbookair").querySelector('button[aria-label="Delete macbookair"]')).not.toBeNull();
    expect(card("macbookair").textContent).toContain("prints nothing");

    const save = buttonByLabel("Save");
    expect(save.disabled).toBe(true);
    expect(document.body.textContent).not.toContain("Unsaved changes");
  });

  it("moves a tick between printers, then saves the whole map", async () => {
    let put: Call | null = null;
    mockFetch((call) => {
      if (!call.url.endsWith("/printer-map/")) return null;
      if (call.method === "PUT") {
        put = call;
        return json(200, { ok: true, data: printerMap() });
      }
      return json(200, { ok: true, data: printerMap() });
    });
    mounted = mount(OpsShopPrinters, { shop, busy: false, onTurnOnPrinters: vi.fn() });
    await settle();

    click(tickBox(card("kitchen-pc"), "Bills"));
    await flush();
    expect(tickBox(card("kitchen-pc"), "Bills").checked).toBe(true);
    expect(tickBox(card("counter-pc"), "Bills").checked).toBe(false);
    expect(tickBox(card("counter-pc"), "Cash drawer").checked).toBe(false);
    expect(tickBox(card("counter-pc"), "Cash drawer").disabled).toBe(true);
    expect(card("kitchen-pc").textContent).toContain("Moved from counter-pc");
    expect(document.body.textContent).toContain("Unsaved changes");

    const save = buttonByLabel("Save");
    expect(save.disabled).toBe(false);
    click(save);
    await settle();

    expect(put).not.toBeNull();
    const body = put!.body as { printers: { id: string; bills: boolean; kot: boolean; cash_drawer: boolean }[]; print_job_timeout_seconds: number };
    expect(body.print_job_timeout_seconds).toBe(15);
    expect(body.printers.map((p) => [p.id, p.bills, p.kot, p.cash_drawer])).toEqual([
      ["p1", false, false, false],
      ["p2", true, true, false],
      ["p3", false, false, false],
    ]);
    expect(document.body.textContent).toContain("Saved.");
  });

  it("shows the server's validation message when Save is refused", async () => {
    mockFetch((call) => {
      if (!call.url.endsWith("/printer-map/")) return null;
      if (call.method === "PUT") {
        return json(400, {
          ok: false,
          data: null,
          error: {
            code: "validation_error",
            message: "Bills can print on only one printer in Main. Untick it on one of: counter-pc, kitchen-pc.",
            details: { printers: "bills" },
          },
          meta: { request_id: "req-42" },
        });
      }
      return json(200, { ok: true, data: printerMap() });
    });
    mounted = mount(OpsShopPrinters, { shop, busy: false, onTurnOnPrinters: vi.fn() });
    await settle();
    click(tickBox(card("counter-pc"), "KOT: Juice counter"));
    await flush();
    click(buttonByLabel("Save"));
    await settle();
    const alert = [...document.querySelectorAll('[role="alert"]')].map((a) => a.textContent).join(" ");
    expect(alert).toContain("Bills can print on only one printer in Main");
    expect(alert).toContain("req-42");
    // The ticks stay so the superadmin can fix them.
    expect(tickBox(card("counter-pc"), "KOT: Juice counter").checked).toBe(true);
  });

  it("keeps unsaved ticks when a poll brings new live status", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      let polls = 0;
      mockFetch((call) => {
        if (!call.url.endsWith("/printer-map/")) return null;
        polls += 1;
        const map = printerMap();
        if (polls > 1) {
          map.printers[1] = { ...map.printers[1], printer_online: false, printer_status: "offline", printer_error: "Paper out" };
        }
        return json(200, { ok: true, data: map });
      });
      mounted = mount(OpsShopPrinters, { shop, busy: false, onTurnOnPrinters: vi.fn() });
      await settle();
      click(tickBox(card("counter-pc"), "KOT"));
      await flush();
      await act(async () => {
        vi.advanceTimersByTime(15_000);
      });
      await settle();
      expect(polls).toBeGreaterThan(1);
      expect(card("kitchen-pc").textContent).toContain("Paper out");
      expect(tickBox(card("counter-pc"), "KOT").checked).toBe(true);
      expect(tickBox(card("kitchen-pc"), "KOT").checked).toBe(false);
      expect(document.body.textContent).toContain("Unsaved changes");
    } finally {
      vi.useRealTimers();
    }
  });

  it("disables ticks on print apps too old to choose, and explains the never-set-up printer", async () => {
    const map = printerMap({
      managed: false,
      printers: [
        printer({ id: "p1", agent_id: "counter-pc", bills: true, kot: true, mode: "default" }),
        printer({ id: "p2", agent_id: "old-pc", agent_version: "0.3.2", supports_routing: false }),
      ],
    });
    mockFetch((call) => (call.url.endsWith("/printer-map/") ? json(200, { ok: true, data: map }) : null));
    mounted = mount(OpsShopPrinters, { shop, busy: false, onTurnOnPrinters: vi.fn() });
    await settle();
    expect(card("counter-pc").textContent).toContain("Not set up yet: the ticks below start when you press Save.");
    expect(card("old-pc").textContent).toContain("Nothing ticked: after you save, this printer prints nothing.");
    expect(card("old-pc").textContent).toContain("Update this print app to 0.4.0 or newer");
    expect(tickBox(card("old-pc"), "Bills").disabled).toBe(true);
    // Never saved: Save is offered so today's routing can be locked in.
    expect(buttonByLabel("Save").disabled).toBe(false);
    expect(document.body.textContent).toContain("Not saved yet");
  });

  it("deletes an offline printer after confirming", async () => {
    let deleted = false;
    mockFetch((call) => {
      if (call.method === "DELETE" && call.url.includes("/print-agents/p3/")) {
        deleted = true;
        return json(200, { ok: true, data: { id: "p3", deleted: true } });
      }
      if (call.url.endsWith("/printer-map/")) {
        const map = printerMap();
        if (deleted) map.printers = map.printers.filter((p) => p.id !== "p3");
        return json(200, { ok: true, data: map });
      }
      return null;
    });
    mounted = mount(OpsShopPrinters, { shop, busy: false, onTurnOnPrinters: vi.fn() });
    await settle();
    click(buttonByLabel("Delete macbookair"));
    await flush();
    const confirm = document.querySelector("[data-dialog-primary]") as HTMLButtonElement;
    expect(confirm.textContent).toContain("Delete printer");
    click(confirm);
    await settle();
    expect(calls.some((c) => c.method === "DELETE" && c.url.includes("/ops/tenants/t1/print-agents/p3/"))).toBe(true);
    expect(document.querySelectorAll(".printer-map-card")).toHaveLength(2);
  });

  it("adds a KOT section with categories and reloads the map", async () => {
    let created = false;
    mockFetch((call) => {
      if (call.method === "POST" && call.url.endsWith("/ops/tenants/t1/kot-sections/")) {
        created = true;
        return json(201, {
          ok: true,
          data: { id: "s-bar", branch_id: "main", code: "bar", name: "Bar", category_ids: ["c-juice"] },
        });
      }
      if (call.url.endsWith("/printer-map/")) {
        const map = printerMap();
        if (created) {
          map.sections = [
            { ...map.sections[0], category_ids: [] },
            { id: "s-bar", branch_id: "main", code: "bar", name: "Bar", category_ids: ["c-juice"] },
          ];
        }
        return json(200, { ok: true, data: map });
      }
      return null;
    });
    mounted = mount(OpsShopPrinters, { shop, busy: false, onTurnOnPrinters: vi.fn() });
    await settle();

    click(buttonByLabel("Add section"));
    await flush();
    const name = document.getElementById("kot-section-name") as HTMLInputElement;
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(name, "Bar");
      name.dispatchEvent(new Event("input", { bubbles: true }));
    });
    const juice = document.getElementById("kot-section-cat-c-juice") as HTMLInputElement;
    // Already in another section: the hint says ticking moves it.
    expect(document.getElementById(juice.getAttribute("aria-describedby")!)?.textContent).toContain("Now in Juice counter");
    click(juice);
    click(buttonByLabel("Add section", 1));
    await settle();

    const post = calls.find((c) => c.method === "POST");
    expect(post?.body).toEqual({ name: "Bar", branch_id: "main", category_ids: ["c-juice"], item_ids: [] });
    expect(document.getElementById("kot-section-name")).toBeNull();
    expect(tickBox(card("counter-pc"), "KOT: Bar")).toBeTruthy();
  });

  it("chooses the paper per printer, any app version, and the shop's browser paper", async () => {
    let put: Call | null = null;
    const map = printerMap({
      printers: [
        printer({ id: "p1", agent_id: "counter-pc", bills: true, agent_version: "0.8.0", supports_paper: true, reported_paper_mm: 58 }),
        printer({ id: "p2", agent_id: "old-pc", kot: true, paper_mm: 80 }),
      ],
    });
    mockFetch((call) => {
      if (!call.url.endsWith("/printer-map/")) return null;
      if (call.method === "PUT") put = call;
      return json(200, { ok: true, data: map });
    });
    mounted = mount(OpsShopPrinters, { shop, busy: false, onTurnOnPrinters: vi.fn() });
    await settle();

    const counter = paperSelect(card("counter-pc"));
    expect(counter.value).toBe("");
    expect([...counter.options].map((o) => o.textContent)).toEqual(["From the print app (58 mm)", "58 mm", "80 mm"]);
    expect(counter.disabled).toBe(false);
    const old = paperSelect(card("old-pc"));
    expect(old.disabled).toBe(false);
    expect(old.value).toBe("80");
    const oldHint = () => document.getElementById(old.getAttribute("aria-describedby")!)?.textContent;
    expect(oldHint()).toBe("This print app (0.7.0) keeps its own paper setting until it's updated to 0.8.0.");

    choose(paperSelect(card("counter-pc")), "80");
    await flush();
    expect(paperSelect(card("counter-pc")).value).toBe("80");
    expect(document.body.textContent).toContain("Unsaved changes");
    expect(card("counter-pc").textContent).toContain("Bills printed from the browser use it too.");

    // The older app takes Bills: browser bills follow its paper now, though the app keeps its own.
    click(tickBox(card("old-pc"), "Bills"));
    choose(paperSelect(card("old-pc")), "58");
    await flush();
    expect(oldHint()).toBe(
      "This print app (0.7.0) keeps its own paper setting until it's updated to 0.8.0. Bills printed from the browser use this now. Starts from the next slip after you save.",
    );
    const shopPaper = document.getElementById("ops-receipt-paper") as HTMLSelectElement;
    expect(shopPaper.value).toBe("80");
    choose(shopPaper, "58");
    await flush();
    click(buttonByLabel("Save"));
    await settle();
    const body = put!.body as { printers: { id: string; paper_mm?: number | null }[]; receipt_paper_mm?: number };
    expect(body.printers[0]).toMatchObject({ id: "p1", paper_mm: 80, bills: false });
    expect(body.printers[1]).toMatchObject({ id: "p2", paper_mm: 58, bills: true });
    expect(body.receipt_paper_mm).toBe(58);
  });

  it("saves only the browser paper for a shop with no print app", async () => {
    let put: Call | null = null;
    const map = printerMap({ managed: false, printers: [] });
    mockFetch((call) => {
      if (!call.url.endsWith("/printer-map/")) return null;
      if (call.method === "PUT") {
        put = call;
        return json(200, { ok: true, data: { ...map, receipt_paper_mm: 58 } });
      }
      return json(200, { ok: true, data: map });
    });
    mounted = mount(OpsShopPrinters, { shop, busy: false, onTurnOnPrinters: vi.fn() });
    await settle();
    expect(document.body.textContent).toContain("No print app connected yet");
    expect(document.getElementById("ops-print-timeout")).toBeNull();
    const shopPaper = document.getElementById("ops-receipt-paper") as HTMLSelectElement;
    expect(document.getElementById(shopPaper.getAttribute("aria-describedby")!)?.textContent).toContain(
      "every bill printed from the browser uses this",
    );
    expect(buttonByLabel("Save").disabled).toBe(true);
    choose(shopPaper, "58");
    await flush();
    expect(buttonByLabel("Save").disabled).toBe(false);
    click(buttonByLabel("Save"));
    await settle();
    expect(put!.body).toEqual({ receipt_paper_mm: 58 }); // no printers: routing stays as it is
    expect(document.body.textContent).toContain("Saved. Bills printed from the browser use this paper.");
    expect((document.getElementById("ops-receipt-paper") as HTMLSelectElement).value).toBe("58");
  });
});

describe("OpsShopPrinters cards like the print app (2026-10-25)", () => {
  it("groups printers by computer, names them as the app does, and shows ticks as chips", async () => {
    const map = printerMap({
      printers: [
        printer({
          id: "p1", agent_id: "lab-mac", device_label: "Counter printer", transport: "network", os_name: "darwin",
          agent_version: "1.0.0", bills: true, cash_drawer: true,
          meta: { computer: "Dev-Mac", printer_id: "counter", printer_name: "127.0.0.1:9101" },
        }),
        printer({
          id: "p2", agent_id: "lab-mac-kitchen", device_label: "Kitchen printer", transport: "cups", os_name: "darwin",
          agent_version: "1.0.0", kot: true, printer_online: false, printer_status: "offline", printer_error: "Mac printer XP_80C is paused",
          meta: { computer: "Dev-Mac", printer_id: "kitchen" },
        }),
        printer({ id: "p3", agent_id: "food-chow", device_label: "foodchow-bt", transport: "bluetooth", agent_version: "0.7.0" }),
      ],
    });
    mockFetch((call) => (call.url.endsWith("/printer-map/") ? json(200, { ok: true, data: map }) : null));
    mounted = mount(OpsShopPrinters, { shop, busy: false, onTurnOnPrinters: vi.fn() });
    await settle();

    const titles = [...document.querySelectorAll(".printer-map-group-title")].map((t) => t.textContent);
    expect(titles).toEqual(["Dev-Mac · Mac · MeelMate Print 1.0.0 · 2 printers", "Older print apps · 1 printer"]);
    const counter = card("lab-mac");
    expect(counter.querySelector("h3")?.textContent).toBe("●Counter printerlab-mac");
    expect(counter.textContent).toContain("LAN · 127.0.0.1:9101");
    const kitchen = card("lab-mac-kitchen");
    expect(kitchen.textContent).toContain("Mac printer");
    expect(kitchen.textContent).toContain("Mac printer XP_80C is paused");
    expect(kitchen.querySelector(".printer-map-dot")?.getAttribute("data-tone")).toBe("warn");
    // An old generic label is not a name: the card shows the agent_id.
    expect(card("food-chow").querySelector("h3")?.textContent).toBe("●food-chow");

    const bills = tickBox(counter, "Bills");
    expect(bills.closest("label")?.className).toContain("printer-map-chip-tick");
    expect(bills.closest("label")?.className).toContain("is-on");
    expect(bills.closest("label")?.getAttribute("title")).toBe("Also credit notes and the day-close Z report.");
    expect(tickBox(kitchen, "Bills").closest("label")?.className).not.toContain("is-on");
    expect(tickBox(kitchen, "Cash drawer").disabled).toBe(true);

    click(tickBox(kitchen, "Bills"));
    await flush();
    expect(kitchen.querySelector(".printer-map-moved")?.textContent).toBe("Bills: Moved from Counter printer");
  });
  it("shows printer trouble, asks for a log, lists logs and views the text", async () => {
    const agents = [
      { id: "p1", agent_id: "counter-pc", log_requested_at: null, last_log: null, failed_30m: 28 },
      { id: "p2", agent_id: "kitchen-pc", log_requested_at: null, last_log: null, failed_30m: 0 },
    ];
    const logRow = {
      id: "l1",
      reason: "restarted_after_freeze",
      created_at: "2026-11-09T09:52:00Z",
      agent_version: "1.2.6",
      computer: "COUNTER",
      size: 2048,
    };
    mockFetch((call) => {
      if (call.url.endsWith("/printer-map/")) return json(200, { ok: true, data: printerMap() });
      if (call.method === "POST" && call.url.endsWith("/print-agents/p1/log-request/")) {
        return json(200, { ok: true, data: { ...agents[0], log_requested_at: new Date().toISOString() } });
      }
      if (call.url.endsWith("/ops/tenants/t1/print-agents/")) return json(200, { ok: true, data: agents });
      if (call.url.endsWith("/print-agents/p1/logs/")) return json(200, { ok: true, data: [logRow] });
      if (call.url.endsWith("/print-agents/p1/logs/l1/")) {
        return json(200, { ok: true, data: { ...logRow, text: "line 1\nline 2 newest" } });
      }
      return null;
    });
    const troubled: OpsShop = {
      ...shop,
      timezone: "Asia/Kolkata",
      print_agents_summary: {
        total: 2,
        online: 1,
        printer_issues: 0,
        last_seen: null,
        trouble: { kind: "app_silent", failed_30m: 28, last_error: "Timed out", since: "2026-11-09T09:44:00Z" },
      },
    };
    mounted = mount(OpsShopPrinters, { shop: troubled, busy: false, onTurnOnPrinters: vi.fn() });
    await settle();

    expect(document.querySelector(".ops-printer-trouble-banner")?.textContent).toContain(
      "28 bills not printed in 30 min · print app not answering",
    );
    const counter = card("counter-pc");
    expect(counter.textContent).toContain("28 failed in the last 30 min");

    click(buttonByLabel("Get log"));
    await settle();
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/ops/tenants/t1/print-agents/p1/log-request/"))).toBe(true);
    const waiting = buttonByLabel("Asked · waiting for the app…");
    expect(waiting.disabled).toBe(true);
    expect(card("counter-pc").contains(waiting)).toBe(true);

    click(buttonByLabel("Logs"));
    await settle();
    expect(card("counter-pc").querySelector(".printer-log-row")?.textContent).toContain(
      "Restarted after a freeze · 2 KB",
    );

    click(buttonByLabel("View"));
    await settle();
    expect(document.querySelector(".printer-log-text")?.textContent).toBe("line 1\nline 2 newest");
  });
  it("shows Paper and Printer check, saves paper low fields with the map, notes a new roll", async () => {
    let put: Call | null = null;
    const paperMap = () =>
      printerMap({
        printers: [
          printer({
            id: "p1",
            agent_id: "counter-pc",
            bills: true,
            paper_mm: 80,
            supports_paper: true,
            paper_low_enabled: true,
            roll_length_m: null,
            paper_low_bills: 5,
            paper: {
              enabled: true,
              low: true,
              source: "counter",
              bills_left: 4,
              used_pct: 96,
              roll_length_m: 50,
              roll_started_at: null,
              sensor: "no_answer",
            },
            capabilities: null,
          }),
        ],
      });
    mockFetch((call) => {
      if (call.method === "PUT") {
        put = call;
        return json(200, { ok: true, data: paperMap() });
      }
      if (call.method === "POST" && call.url.endsWith("/print-agents/p1/new-roll/")) return json(200, { ok: true, data: {} });
      if (call.url.endsWith("/printer-map/")) return json(200, { ok: true, data: paperMap() });
      return null;
    });
    mounted = mount(OpsShopPrinters, { shop, busy: false, onTurnOnPrinters: vi.fn() });
    await settle();

    const counter = card("counter-pc");
    expect(counter.textContent).toContain("Paper low · roll 96% used · about 4 bills left");
    expect(counter.textContent).toContain("Not checked yet · open MeelMate Print → Check printer");
    const roll = counter.querySelector('input[id$="-roll"]') as HTMLInputElement;
    expect(roll.placeholder).toBe("50");

    const warn = counter.querySelector('input[id$="-warn"]') as HTMLInputElement;
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(warn, "8");
      warn.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await flush();
    click(buttonByLabel("Save"));
    await settle();
    expect(put).not.toBeNull();
    expect((put as unknown as Call).body).toMatchObject({
      printers: [{ id: "p1", paper_low_enabled: true, roll_length_m: null, paper_low_bills: 8 }],
    });

    click(buttonByLabel("New roll fitted"));
    await flush();
    const confirm = document.querySelector("[data-dialog-primary]") as HTMLButtonElement;
    expect(document.body.textContent).toContain("Fitted a new paper roll?");
    click(confirm);
    await settle();
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/ops/tenants/t1/print-agents/p1/new-roll/"))).toBe(true);
  });
  it("shows the setup checklist, saves the 1.2.7 switches, paper use and the bill logo", async () => {
    let put: Call | null = null;
    const featured = () =>
      printerMap({
        sections: [],
        printers: [
          printer({
            id: "p1",
            agent_id: "counter-pc",
            bills: true,
            backup_route_enabled: false,
            backup_route: null,
            backup_printer_id: null,
            self_check_enabled: true,
            kot_buzzer: false,
            reprint_last_enabled: true,
            printer_warning: "Cover open",
            self_check: { at: "2026-11-10T03:32:00Z", ok: false, problems: ["Paper low"] },
            capabilities: {
              checked_at: "2026-11-10T03:00:00Z",
              answers_status: true,
              paper_sensor: "near_end",
              cover_sensor: true,
              cutter: "yes",
              drawer: "no",
              paper_mm: 80,
              connections: [
                { transport: "usb", label: "USB", address: "" },
                { transport: "network", label: "WiFi", address: "192.168.1.50" },
              ],
            },
            setup: {
              all_set: false,
              done: 8,
              total: 9,
              steps: [
                { key: "connected", label: "Print app connected", state: "done", hint: "" },
                { key: "backup_route", label: "WiFi backup", state: "todo", hint: "This printer also has WiFi: turn on backup" },
                { key: "drawer", label: "Cash drawer", state: "na", hint: "" },
              ],
            },
          }),
          printer({ id: "p2", agent_id: "kitchen-pc", kot: true, backup_route_enabled: false, setup: { all_set: true, done: 5, total: 5, steps: [] } }),
        ],
      });
    mockFetch((call) => {
      if (call.method === "PUT") {
        put = call;
        return json(200, { ok: true, data: featured() });
      }
      if (call.url.endsWith("/printer-map/")) return json(200, { ok: true, data: featured() });
      if (call.url.includes("/ops/tenants/t1/paper-use/")) {
        return json(200, {
          ok: true,
          data: [{ agent_id: "counter-pc", name: "Counter", rolls_used: 1.4, days: [{ date: "2026-11-09", slips: 120, bills: 100, metres: 9.6 }] }],
        });
      }
      if (call.url.endsWith("/ops/tenants/t1/bill-logo/")) {
        return json(200, { ok: true, data: { bill_logo_url: null, bill_logo_enabled: false } });
      }
      return null;
    });
    mounted = mount(OpsShopPrinters, { shop, busy: false, onTurnOnPrinters: vi.fn() });
    await settle();

    const counter = card("counter-pc");
    expect(counter.querySelector(".printer-setup-title")?.textContent).toBe("Setup 8 of 9 · 1 to do");
    expect(counter.querySelector('[data-state="todo"]')?.textContent).toContain("This printer also has WiFi: turn on backup");
    expect(counter.querySelector('[data-state="na"]')?.textContent).toContain("Not on this printer");
    expect(card("kitchen-pc").querySelector(".printer-setup-title")?.textContent).toContain("All set");
    expect(document.body.textContent).toContain("Printers: 1 to do");
    expect(counter.textContent).toContain("Cover open");
    expect(counter.textContent).toContain("Paper low");
    // Buzzer only on KOT printers.
    expect(counter.querySelector('input[id$="-buzzer"]')).toBeNull();
    expect(card("kitchen-pc").querySelector('input[id$="-buzzer"]')).not.toBeNull();
    click(tickBox(counter, "WiFi backup"));
    await flush();
    const backup = counter.querySelector('select[id$="-backup-printer"]') as HTMLSelectElement;
    choose(backup, "p2");
    await flush();
    click(buttonByLabel("Save"));
    await settle();
    expect((put as unknown as Call).body).toMatchObject({
      printers: [
        {
          id: "p1",
          backup_route_enabled: true,
          backup_route: { transport: "network", host: "192.168.1.50", port: 9100 },
          backup_printer_id: "p2",
        },
        { id: "p2" },
      ],
    });

    expect(document.body.textContent).toContain("Paper used, last 7 days");
    expect(document.body.textContent).toContain("≈ 1.4 rolls a week");
    expect(document.body.textContent).toContain("9.6 m");
    expect(document.body.textContent).toContain("No logo yet");
  });
});
