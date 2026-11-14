import { act, createElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { KOT_POLL_MS, KOT_POLL_WINDOW_MS, KotPrintStatus } from "@/components/pos/KotPrintStatus";
import { PrinterStatusPill } from "@/components/pos/PrinterStatusPill";
import { loadPosPrintGate, resetPosPrintGate } from "@/lib/pos/printGate";

import { click, mount, type Mounted } from "./renderHelpers";

const ORDER = "11111111-2222-4333-8444-555555555555";

type Call = { url: string; method: string };

let mounted: Mounted | null = null;
let calls: Call[] = [];
let features = ["billing.pos", "hardware.print"];
let kotOnSend = true;
let billOnClose = true;
let kotJobs: Record<string, unknown>[] = [];
let agents: Record<string, unknown>[] = [];
let retryStatus = 200;

function ok(data: unknown, status = 200) {
  const body = status < 400 ? { ok: true, data, meta: { request_id: "rid-1" } } : data;
  return Promise.resolve(
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
}

function job(over: Record<string, unknown>) {
  return {
    id: "j1",
    kind: "kot",
    status: "pending",
    payload: { kot_type: "new", kot_seq: 3 },
    invoice: null,
    order: ORDER,
    error_message: "",
    device_label: "",
    printed_at: null,
    queued_at: "2026-10-17T14:00:00Z",
    created_at: "2026-10-17T14:00:00Z",
    station: "s1",
    station_code: "kitchen",
    station_name: "Kitchen",
    claimed_at: null,
    claimed_by: "",
    ...over,
  };
}

beforeEach(() => {
  vi.useFakeTimers();
  resetPosPrintGate();
  localStorage.setItem("meelmate.pos.tenant_slug", "democafe");
  localStorage.setItem("meelmate.pos.token", "t0ken");
  features = ["billing.pos", "hardware.print"];
  kotOnSend = true;
  billOnClose = true;
  kotJobs = [];
  agents = [];
  retryStatus = 200;
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init: RequestInit = {}) => {
      const method = init.method || "GET";
      calls.push({ url, method });
      if (url.endsWith("/tenant/me/")) return ok({ features, slug: "democafe" });
      if (url.endsWith("/print-jobs/settings/")) {
        return ok({ print_job_timeout_seconds: 15, print_bill_on_close: billOnClose, print_kot_on_send: kotOnSend, branches: [] });
      }
      if (url.endsWith("/print-jobs/agents/")) return ok(agents);
      if (url.endsWith("/new-roll/")) return ok({});
      if (url.includes("/retry/")) {
        return retryStatus === 200
          ? ok(job({ status: "pending" }))
          : ok({ ok: false, error: { code: "print_error", message: "Only failed jobs can be retried" }, meta: { request_id: "rid-9" } }, retryStatus);
      }
      if (url.includes("/print-jobs/?order=")) return ok(kotJobs);
      return ok(null, 404);
    }),
  );
});

afterEach(() => {
  mounted?.unmount();
  mounted = null;
  document.body.innerHTML = "";
  localStorage.clear();
  vi.useRealTimers();
});

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

const kotPolls = () => calls.filter((c) => c.url.includes("/print-jobs/?order=")).length;

describe("KotPrintStatus", () => {
  it("polls ?order=&kind=kot while a KOT is on its way, then stops when printed", async () => {
    kotJobs = [job({ status: "pending" })];
    mounted = mount(KotPrintStatus, { orderId: ORDER, refreshKey: 0 });
    await advance(0);
    const strip = mounted.container.querySelector(".kot-status");
    expect(strip?.getAttribute("aria-live")).toBe("polite");
    expect(mounted.container.textContent).toContain("KOT 3 · Kitchen — Sent");
    expect(calls.find((c) => c.url.includes("/print-jobs/?order="))?.url).toContain(
      `order=${ORDER}&kind=kot&limit=20`,
    );

    kotJobs = [job({ status: "printing" })];
    await advance(KOT_POLL_MS);
    expect(mounted.container.textContent).toContain("Printing");

    kotJobs = [job({ status: "printed" })];
    await advance(KOT_POLL_MS);
    expect(mounted.container.textContent).toContain("Printed ✓");
    const after = kotPolls();
    await advance(KOT_POLL_MS * 4);
    expect(kotPolls()).toBe(after); // all final → no more polls
  });

  it("gives up after the 60 s window and starts again on the next send", async () => {
    kotJobs = [job({ status: "pending" })];
    mounted = mount(KotPrintStatus, { orderId: ORDER, refreshKey: 0 });
    await advance(0);
    for (let t = 0; t <= KOT_POLL_WINDOW_MS + KOT_POLL_MS; t += KOT_POLL_MS) await advance(KOT_POLL_MS);
    const stopped = kotPolls();
    expect(stopped).toBeGreaterThan(30); // ~every 1.5 s for 60 s
    await advance(KOT_POLL_MS * 4);
    expect(kotPolls()).toBe(stopped);

    act(() => mounted!.root.render(createElement(KotPrintStatus, { orderId: ORDER, refreshKey: 1 })));
    await advance(0);
    expect(kotPolls()).toBe(stopped + 1);
  });

  it("shows the error and retries a failed KOT", async () => {
    kotJobs = [job({ status: "failed", error_message: "Timed out after 15s waiting for printer" })];
    mounted = mount(KotPrintStatus, { orderId: ORDER, refreshKey: 0 });
    await advance(0);
    expect(mounted.container.textContent).toContain("Not printed");
    expect(mounted.container.textContent).toContain("Timed out after 15s waiting for printer");

    kotJobs = [job({ status: "pending" })];
    const retry = mounted.container.querySelector<HTMLButtonElement>(".kot-chip__retry")!;
    expect(retry.getAttribute("aria-label")).toBe("Retry KOT 3 · Kitchen");
    click(retry);
    expect(mounted.container.textContent).toContain("Sent"); // optimistic
    await advance(0);
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/print-jobs/j1/retry/"))).toBe(true);
    const before = kotPolls();
    kotJobs = [job({ status: "printed" })];
    await advance(KOT_POLL_MS);
    expect(kotPolls()).toBeGreaterThan(before);
    expect(mounted.container.textContent).toContain("Printed");
  });

  it("reverts and shows the server error (with ref) when a retry is refused", async () => {
    kotJobs = [job({ status: "failed", error_message: "Paper out" })];
    retryStatus = 400;
    mounted = mount(KotPrintStatus, { orderId: ORDER, refreshKey: 0 });
    await advance(0);
    click(mounted.container.querySelector<HTMLButtonElement>(".kot-chip__retry")!);
    await advance(0);
    const alert = mounted.container.querySelector('[role="alert"]');
    expect(alert?.textContent).toContain("Only failed jobs can be retried");
    expect(alert?.textContent).toContain("rid-9");
  });

  it("renders nothing and never polls when the Printers module or KOT printing is off", async () => {
    kotJobs = [job({ status: "pending" })];
    features = ["billing.pos"];
    mounted = mount(KotPrintStatus, { orderId: ORDER, refreshKey: 0 });
    await advance(KOT_POLL_MS * 3);
    expect(mounted.container.innerHTML).toBe("");
    expect(kotPolls()).toBe(0);
    mounted.unmount();

    resetPosPrintGate();
    features = ["billing.pos", "hardware.print"];
    kotOnSend = false;
    mounted = mount(KotPrintStatus, { orderId: ORDER, refreshKey: 0 });
    await advance(KOT_POLL_MS * 3);
    expect(mounted.container.innerHTML).toBe("");
    expect(kotPolls()).toBe(0);
  });

  it("renders nothing when the order has no KOT jobs or the id is not a UUID", async () => {
    mounted = mount(KotPrintStatus, { orderId: ORDER, refreshKey: 0 });
    await advance(0);
    expect(mounted.container.innerHTML).toBe("");
    mounted.unmount();

    mounted = mount(KotPrintStatus, { orderId: "local-123", refreshKey: 0 });
    await advance(0);
    expect(kotPolls()).toBe(1); // only the first (UUID) mount asked
  });
});

describe("PrinterStatusPill", () => {
  const agent = (over: Record<string, unknown>) => ({
    id: "a1",
    agent_id: "counter-mac",
    device_label: "",
    transport: "bluetooth",
    os_name: "darwin",
    agent_version: "0.6.0",
    printer_status: "online",
    meta: {},
    last_seen: null,
    last_poll_at: null,
    is_online: true,
    printer_online: true,
    printer_error: "",
    station_ids: [],
    stations: [],
    declared_stations: [],
    branch_code: "",
    routing: "all",
    ...over,
  });

  it("shows printer online / offline with the error, polling every 15 s", async () => {
    agents = [agent({})];
    mounted = mount(PrinterStatusPill, {});
    await advance(0);
    expect(mounted.container.querySelector(".printer-pill.is-online")?.textContent).toContain("Printer online");

    agents = [agent({ printer_online: false, printer_status: "offline", printer_error: "Bluetooth link down" })];
    await advance(15_000);
    const pill = mounted.container.querySelector(".printer-pill.is-offline");
    expect(pill?.querySelector("summary")?.textContent).toContain("Printer offline");
    expect(pill?.querySelector(".printer-pill__detail")?.textContent).toBe("Bluetooth link down");

    agents = [agent({ is_online: false, printer_online: false })];
    await advance(15_000);
    expect(mounted.container.querySelector(".printer-pill.is-app-offline")?.textContent).toContain(
      "Print app offline",
    );
  });

  it("shows on a bills-only counter (KOT printing off) and hides when nothing prints", async () => {
    agents = [agent({})];
    kotOnSend = false;
    mounted = mount(PrinterStatusPill, {});
    await advance(0);
    expect(mounted.container.querySelector(".printer-pill.is-online")?.textContent).toContain("Printer online");
    mounted.unmount();

    resetPosPrintGate();
    calls = [];
    billOnClose = false;
    mounted = mount(PrinterStatusPill, {});
    await advance(0);
    expect(mounted.container.innerHTML).toBe("");
    expect(calls.some((c) => c.url.endsWith("/print-jobs/agents/"))).toBe(false);
  });

  it("turns amber for paper low on a bill printer and notes a new roll", async () => {
    const low = { enabled: true, low: true, source: "counter", bills_left: 4, used_pct: 96, roll_length_m: 50, roll_started_at: null, sensor: null };
    agents = [
      agent({ id: "k1", agent_id: "kitchen", routing: "stations", stations: [{ id: "s", code: "k", name: "Kitchen", branch_id: "b", is_receipt: false }], paper: { ...low, sensor: "out", source: "sensor" } }),
      agent({ id: "a1", routing: "stations", stations: [{ id: "r", code: "r", name: "Bills", branch_id: "b", is_receipt: true }], paper: low }),
    ];
    mounted = mount(PrinterStatusPill, {});
    await advance(0);
    const pill = mounted.container.querySelector(".printer-pill.is-paper-warn");
    expect(pill?.querySelector("summary")?.textContent).toBe("Paper low · about 4 bills left");

    agents = [agent({ id: "a1", routing: "stations", stations: [{ id: "r", code: "r", name: "Bills", branch_id: "b", is_receipt: true }], paper: { ...low, sensor: "out", source: "sensor" } })];
    await advance(15_000);
    expect(mounted.container.querySelector(".printer-pill.is-paper-out summary")?.textContent).toBe("Paper out");

    const roll = [...mounted.container.querySelectorAll("button")].find((b) => b.textContent === "New roll fitted")!;
    await act(async () => {
      roll.click();
    });
    expect(document.body.textContent).toContain("Fitted a new paper roll?");
    const confirm = document.querySelector("[data-dialog-primary]") as HTMLButtonElement;
    await act(async () => {
      confirm.click();
    });
    await advance(0);
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/print-jobs/agents/a1/new-roll/"))).toBe(true);
  });

  it("shows the printer's own warning and a failed morning check", async () => {
    agents = [agent({ printer_warning: "Cover open" })];
    mounted = mount(PrinterStatusPill, {});
    await advance(0);
    expect(mounted.container.querySelector(".printer-pill.is-paper-warn summary")?.textContent).toBe("Cover open");

    agents = [agent({ self_check: { at: new Date().toISOString(), ok: false, problems: ["WiFi backup not reachable"] } })];
    await advance(15_000);
    expect(mounted.container.querySelector(".printer-pill.is-paper-warn summary")?.textContent).toBe(
      "Printer check: WiFi backup not reachable",
    );
    expect(mounted.container.querySelector("button")).toBeNull(); // New roll only for paper

    agents = [agent({ printer_warning: "Cover open", printer_online: false, printer_status: "offline", printer_error: "USB unplugged" })];
    await advance(15_000);
    expect(mounted.container.querySelector(".printer-pill.is-offline summary")?.textContent).toContain("Printer offline");
  });

  it("is hidden when the shop has no agents or the module is off", async () => {
    mounted = mount(PrinterStatusPill, {});
    await advance(0);
    expect(mounted.container.innerHTML).toBe("");
    mounted.unmount();

    resetPosPrintGate();
    calls = [];
    features = ["billing.pos"];
    agents = [agent({})];
    mounted = mount(PrinterStatusPill, {});
    await advance(0);
    expect(mounted.container.innerHTML).toBe("");
    expect(calls.some((c) => c.url.endsWith("/print-jobs/agents/"))).toBe(false);
  });
});

describe("shop shape (pos.md § Counter ticket)", () => {
  it("says a bills-only counter has no tables and no kitchen", async () => {
    kotOnSend = false;
    await expect(loadPosPrintGate("a")).resolves.toMatchObject({ shape: { tables: false, kitchen: false } });
  });

  it("counts KOT printing or the kitchen screen as a kitchen, and tables.floor as tables", async () => {
    await expect(loadPosPrintGate("b")).resolves.toMatchObject({ shape: { tables: false, kitchen: true } });

    resetPosPrintGate();
    kotOnSend = false;
    features = ["billing.pos", "orders.kds", "tables.floor"];
    await expect(loadPosPrintGate("c")).resolves.toMatchObject({ shape: { tables: true, kitchen: true } });
  });
});
