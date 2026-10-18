import { createElement, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const replace = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace, push: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/admin/printer",
}));
// The shell (nav, plan gates, session menus) is not under test here.
vi.mock("@/components/admin/AdminShell", () => ({
  AdminShell: ({ children }: { children: ReactNode }) => createElement("main", null, children),
}));

import PrinterPage from "@/app/admin/printer/page";
import type { PrintAgent, PrintJobRow } from "@/lib/printing";

import { click, flush, mount, type Mounted } from "./renderHelpers";

type Call = { url: string; method: string; body: unknown };

const agent = (over: Partial<PrintAgent>): PrintAgent => ({
  id: "a1",
  agent_id: "counter-pc",
  device_label: "",
  transport: "usb",
  os_name: "windows",
  agent_version: "0.7.0",
  printer_status: "online",
  printer_online: true,
  printer_error: "",
  last_seen: "2026-10-18T07:00:00Z",
  last_poll_at: null,
  is_online: true,
  station_ids: [],
  stations: [],
  declared_stations: [],
  branch_code: "",
  routing: "stations",
  prints_nothing: false,
  ...over,
});

const failedJob = (over: Partial<PrintJobRow>): PrintJobRow => ({
  id: "j1",
  kind: "bill",
  status: "failed",
  payload: { invoice_number: "INV-0042" },
  invoice: null,
  order: null,
  error_message: "Paper out",
  device_label: "",
  printed_at: null,
  queued_at: "2026-10-18T07:11:00Z",
  created_at: "2026-10-18T07:11:00Z",
  station: null,
  station_code: "",
  station_name: "",
  claimed_at: null,
  claimed_by: "",
  ...over,
});

const AGENTS: PrintAgent[] = [
  agent({
    id: "a1",
    agent_id: "counter-pc",
    stations: [{ id: "r", code: "bills", name: "Bills", branch_id: "b1", is_receipt: true, is_default_kitchen: false }],
  }),
  agent({
    id: "a2",
    agent_id: "kitchen-pc",
    printer_online: false,
    printer_status: "offline",
    printer_error: "Paper out",
    stations: [{ id: "k", code: "kitchen", name: "Kitchen", branch_id: "b1", is_receipt: false, is_default_kitchen: true }],
  }),
  agent({ id: "a3", agent_id: "macbookair", is_online: false, printer_online: false, routing: "none", prints_nothing: true }),
];

const SETTINGS = {
  print_job_timeout_seconds: 15,
  print_bill_on_close: true,
  print_kot_on_send: true,
  print_copies: { copies: { bill: 2, kot: 1, credit_note: 1, z_report: 1 }, custom: true },
  branches: [
    {
      branch_id: "b1",
      branch_name: "Main",
      branch_code: "main",
      is_default: true,
      cash_drawer_enabled: true,
      drawer_pin: 0,
      routing_managed: true,
    },
  ],
};

function json(status: number, body: unknown) {
  return Promise.resolve(
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
}

let mounted: Mounted | null = null;
let calls: Call[] = [];

function mockFetch(failed: PrintJobRow[]) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init: RequestInit = {}) => {
      const call: Call = { url, method: init.method || "GET", body: init.body ? JSON.parse(String(init.body)) : undefined };
      calls.push(call);
      if (url.endsWith("/print-jobs/agents/")) return json(200, { ok: true, data: AGENTS });
      if (url.endsWith("/print-jobs/settings/")) return json(200, { ok: true, data: SETTINGS });
      if (url.includes("status=failed")) return json(200, { ok: true, data: failed });
      if (url.includes("status=printed")) return json(200, { ok: true, data: [] });
      if (url.includes("/retry/")) return json(200, { ok: true, data: { retried: 1 } });
      if (url.includes("/modifier-groups/")) return json(200, { ok: true, data: [] });
      return json(404, { ok: false, data: null, error: { code: "not_found", message: "Not found" } });
    }),
  );
}

async function settle() {
  for (let i = 0; i < 6; i += 1) await flush();
}

beforeEach(() => {
  localStorage.setItem("meelmate.admin.tenant_slug", "democafe");
  localStorage.setItem("meelmate.admin.token", "t0ken");
  replace.mockReset();
});

afterEach(() => {
  mounted?.unmount();
  mounted = null;
  document.body.innerHTML = "";
  localStorage.clear();
  vi.unstubAllGlobals();
});

describe("Admin → Printer (read-only)", () => {
  it("lists printers with live state and what each prints, and no setup controls", async () => {
    mockFetch([]);
    mounted = mount(PrinterPage, {});
    await settle();
    const text = document.body.textContent || "";
    const rows = [...document.querySelectorAll(".printer-list-row")].map((r) => r.textContent || "");
    expect(rows).toHaveLength(3);
    expect(rows[0]).toContain("counter-pc");
    expect(rows[0]).toContain("Live");
    expect(rows[0]).toContain("Prints: Bills, Cash drawer");
    expect(rows[1]).toContain("Printer offline — Paper out");
    expect(rows[1]).toContain("Prints: KOT");
    expect(rows[2]).toContain("Offline");
    expect(rows[2]).toContain("Prints: Nothing");
    expect(text).toContain("Copies: Bill 2 · KOT 1");
    expect(text).toContain("Printer setup is managed by MeelMate support.");
    // Nothing to edit: no stations, drawer, timeout, assign or remove controls.
    expect(text).not.toMatch(/station/i);
    expect(document.querySelector('button[aria-label^="Remove"]')).toBeNull();
    expect(document.querySelector("select")).toBeNull();
    expect(document.querySelector('input[type="number"]')).toBeNull();
    expect(calls.every((c) => c.method === "GET")).toBe(true);
    expect(calls.some((c) => c.url.includes("/print-jobs/stations/"))).toBe(false);
  });

  it("retries one failed slip or all of them", async () => {
    mockFetch([failedJob({}), failedJob({ id: "j2", kind: "kot", payload: { order_number: "#18" }, error_message: "offline" })]);
    mounted = mount(PrinterPage, {});
    await settle();
    expect(document.body.textContent).toContain("Failed (2)");
    click(document.querySelector('button[aria-label="Retry Bill INV-0042"]')!);
    await settle();
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/print-jobs/j1/retry/"))).toBe(true);

    const all = [...document.querySelectorAll("button")].find((b) => b.getAttribute("aria-label") === "Retry all")!;
    click(all);
    await settle();
    const bulk = calls.find((c) => c.method === "POST" && c.url.endsWith("/print-jobs/retry/"));
    expect(bulk?.body).toEqual({});
  });
});
