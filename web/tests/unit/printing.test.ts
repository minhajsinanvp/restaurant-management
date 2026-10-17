import { describe, expect, it } from "vitest";

import {
  KOT_CHIP_STATUS_TEXT,
  MODIFIER_AGENT_VERSION,
  agentPrinterError,
  agentPrinterOnline,
  agentPrinterStatusText,
  kotBatchActive,
  kotChip,
  latestKotBatch,
  modifierAgentWarning,
  printerPillState,
  printJobKindLabel,
  printJobLabel,
  routingWarnings,
  stationCodeOptions,
  versionAtLeast,
  type PrintAgent,
  type PrintJobRow,
  type PrintStation,
} from "@/lib/printing";

const job = (kind: string, payload: Record<string, unknown>, station_name = "") => ({
  id: "0123456789abcdef",
  kind,
  payload,
  station_name,
});

const station = (over: Partial<PrintStation>): PrintStation => ({
  id: "s1",
  branch_id: "b1",
  branch_name: "Main",
  code: "kitchen",
  name: "Kitchen",
  is_default_kitchen: false,
  is_receipt: false,
  sort_order: 0,
  agent_ids: [],
  ...over,
});

const agent = (over: Partial<PrintAgent>): PrintAgent => ({
  id: "a1",
  agent_id: "pc",
  device_label: "",
  transport: "usb",
  os_name: "darwin",
  agent_version: "0.4.0",
  printer_status: "online",
  last_seen: null,
  last_poll_at: null,
  is_online: true,
  station_ids: [],
  stations: [],
  declared_stations: [],
  branch_code: "",
  routing: "all",
  ...over,
});

describe("printJobLabel", () => {
  it("labels KOTs with type, station, order and table", () => {
    expect(printJobLabel(job("kot", { order_number: "ORD-12", table_label: "T4", kot_type: "new" }, "Bar"))).toBe(
      "KOT · Bar · ORD-12 · T4",
    );
    expect(printJobLabel(job("kot", { order_number: "ORD-12", kot_type: "addon", station_name: "Kitchen" }))).toBe(
      "ADD-ON KOT · Kitchen · ORD-12",
    );
    expect(printJobLabel(job("kot", { order_number: "ORD-12", kot_type: "cancel" }))).toBe("Cancel KOT · ORD-12");
  });

  it("labels bills, credit notes, Z reports and drawer kicks", () => {
    expect(printJobLabel(job("bill", { invoice_number: "MM/26-27/0042", is_duplicate: true }, "Counter"))).toBe(
      "Bill MM/26-27/0042 (duplicate) · Counter",
    );
    expect(
      printJobLabel(job("credit_note", { credit_note_number: "CN/26-27/0003", original_invoice_number: "MM/1" })),
    ).toBe("Credit note CN/26-27/0003 · against MM/1");
    expect(printJobLabel(job("z_report", { kind: "z", number: 3, business_date: "2026-10-16" }))).toBe(
      "Z report #3 · 2026-10-16",
    );
    expect(printJobLabel(job("z_report", { kind: "x" }))).toBe("X report");
    expect(printJobLabel(job("drawer_kick", { reason: "no_sale" }))).toBe("Drawer kick · no sale");
    expect(printJobLabel(job("drawer_kick", { reason: "cash_payment", invoice_number: "MM/7" }))).toBe(
      "Drawer kick · cash MM/7",
    );
    expect(printJobLabel(job("label", {}))).toBe("label · 01234567");
    expect(printJobKindLabel("credit_note")).toBe("Credit note");
  });
});

describe("versionAtLeast", () => {
  it("compares dotted versions", () => {
    expect(versionAtLeast("0.4.0", "0.4.0")).toBe(true);
    expect(versionAtLeast("0.10.1", "0.4.0")).toBe(true);
    expect(versionAtLeast("0.3.9", "0.4.0")).toBe(false);
    expect(versionAtLeast("", "0.4.0")).toBe(false);
  });
});

describe("stationCodeOptions", () => {
  it("dedupes codes across branches", () => {
    const opts = stationCodeOptions([
      station({ id: "1", code: "bar", name: "Bar", sort_order: 2 }),
      station({ id: "2", code: "kitchen", name: "Kitchen", sort_order: 1 }),
      station({ id: "3", code: "bar", name: "Beach bar", branch_id: "b2", sort_order: 2 }),
    ]);
    expect(opts).toEqual([
      { code: "kitchen", name: "Kitchen" },
      { code: "bar", name: "Bar" },
    ]);
  });
});

describe("routingWarnings", () => {
  it("is quiet without stations or with a catch-all agent", () => {
    expect(routingWarnings([], [agent({})])).toEqual([]);
    expect(routingWarnings([station({})], [agent({ routing: "all" })])).toEqual([]);
  });

  it("warns when every agent has stations but no receipt / default kitchen exists", () => {
    const kitchen = station({ id: "k", code: "kitchen" });
    const bar = station({ id: "b", code: "bar", name: "Bar" });
    const warnings = routingWarnings(
      [kitchen, bar],
      [agent({ routing: "stations", stations: [{ id: "k", code: "kitchen", name: "Kitchen", branch_id: "b1" }] })],
    );
    expect(warnings.some((w) => w.startsWith("No receipt station"))).toBe(true);
    expect(warnings.some((w) => w.startsWith("No default kitchen station"))).toBe(true);
    expect(warnings.some((w) => w.includes("No agent prints Bar"))).toBe(true);
  });
});

describe("modifierAgentWarning", () => {
  it("is quiet without live modifier groups or when every agent is on 0.5.0+", () => {
    expect(modifierAgentWarning([agent({ agent_version: "0.4.0" })], 0)).toBeNull();
    expect(
      modifierAgentWarning([agent({ agent_version: "0.5.0" }), agent({ agent_version: "0.6.1" })], 2),
    ).toBeNull();
    expect(modifierAgentWarning([], 3)).toBeNull();
  });

  it("names every older or unknown-version agent", () => {
    const msg = modifierAgentWarning(
      [
        agent({ agent_id: "counter", agent_version: "0.4.2" }),
        agent({ agent_id: "bar", agent_version: "" }),
        agent({ agent_id: "grill-pc", agent_version: "0.5.0" }),
      ],
      1,
    );
    expect(MODIFIER_AGENT_VERSION).toBe("0.5.0");
    expect(msg).toContain("counter (v0.4.2)");
    expect(msg).toContain("bar (version unknown)");
    expect(msg).not.toContain("grill-pc");
    expect(msg).toContain("until the agent is updated to 0.5.0");
  });
});

describe("agent printer status (agent 0.6.0)", () => {
  it("uses printer_online / printer_error, else falls back for older servers", () => {
    expect(agentPrinterOnline(agent({ printer_online: false, printer_status: "online" }))).toBe(false);
    expect(agentPrinterOnline(agent({ printer_status: "online" }))).toBe(true);
    expect(agentPrinterOnline(agent({ printer_status: "offline" }))).toBe(false);
    expect(agentPrinterOnline(agent({ printer_status: "online", is_online: false }))).toBe(false);
    expect(agentPrinterError(agent({ printer_error: "No paper" }))).toBe("No paper");
    expect(agentPrinterError(agent({ meta: { printer_error: " BT link down " } }))).toBe("BT link down");
    expect(agentPrinterError(agent({}))).toBe("");
  });

  it("describes an agent row for Admin → Printer", () => {
    const meta = { printer_name: "BlueTooth Printer" };
    expect(agentPrinterStatusText(agent({ printer_online: true, meta }))).toBe("Printer online · BlueTooth Printer");
    expect(
      agentPrinterStatusText(
        agent({ printer_online: false, printer_status: "offline", printer_error: "Not paired", meta }),
      ),
    ).toBe("Printer offline · BlueTooth Printer — Not paired");
    expect(agentPrinterStatusText(agent({ printer_online: false, printer_status: "unknown" }))).toBe(
      "Printer not checked yet",
    );
    expect(agentPrinterStatusText(agent({ is_online: false }))).toBe("Print app not running");
  });
});

describe("printerPillState", () => {
  it("is hidden while loading and when the shop has no agents", () => {
    expect(printerPillState(null).tone).toBe("hidden");
    expect(printerPillState([]).tone).toBe("hidden");
  });

  it("is green when a running agent reaches its printer", () => {
    const s = printerPillState([
      agent({ printer_online: true, meta: { printer_name: "BlueTooth Printer" } }),
      agent({ agent_id: "old-laptop", is_online: false, printer_online: false }), // retired row
    ]);
    expect(s).toMatchObject({ tone: "online", label: "Printer online" });
    expect(s.title).toContain("BlueTooth Printer");
  });

  it("is amber with the agent's error when the app is up but the printer is not", () => {
    const s = printerPillState([
      agent({ printer_online: false, printer_status: "offline", printer_error: "Bluetooth link down" }),
    ]);
    expect(s).toEqual({ tone: "offline", label: "Printer offline", title: "Bluetooth link down" });
    // Older server: no printer_online / printer_error → printer_status + meta.printer_error.
    const legacy = printerPillState([agent({ printer_status: "offline", meta: { printer_error: "USB unplugged" } })]);
    expect(legacy).toEqual({ tone: "offline", label: "Printer offline", title: "USB unplugged" });
    expect(printerPillState([agent({ printer_status: "offline" })]).title).toMatch(/cannot reach the printer/);
  });

  it("stays amber when one of several printers is down, naming it", () => {
    const s = printerPillState([
      agent({ agent_id: "counter", printer_online: true }),
      agent({
        agent_id: "kitchen",
        device_label: "Kitchen PC",
        printer_online: false,
        printer_status: "offline",
        printer_error: "Paper out",
      }),
    ]);
    expect(s.tone).toBe("offline");
    expect(s.title).toBe("Kitchen PC: Paper out");
  });

  it("says not checked while every running agent reports unknown", () => {
    const s = printerPillState([agent({ printer_online: false, printer_status: "unknown" })]);
    expect(s).toMatchObject({ tone: "offline", label: "Printer not checked" });
  });

  it("is red when no print app is running", () => {
    const s = printerPillState([agent({ agent_id: "counter-mac", is_online: false, printer_online: false })]);
    expect(s).toMatchObject({ tone: "app-offline", label: "Print app offline" });
    expect(s.title).toContain("counter-mac");
  });
});

const kot = (over: Partial<PrintJobRow>): PrintJobRow => ({
  id: "j1",
  kind: "kot",
  status: "pending",
  payload: { kot_type: "new", kot_seq: 1 },
  invoice: null,
  order: "o1",
  error_message: "",
  device_label: "",
  printed_at: null,
  queued_at: "2026-10-17T14:00:00Z",
  created_at: "2026-10-17T14:00:00Z",
  station: null,
  station_code: "",
  station_name: "",
  claimed_at: null,
  claimed_by: "",
  ...over,
});

describe("latestKotBatch", () => {
  it("keeps the jobs made within 5 s of the newest KOT, sorted by station", () => {
    const jobs = [
      kot({ id: "old", created_at: "2026-10-17T13:50:00Z", station_name: "Kitchen" }),
      kot({ id: "kitchen", created_at: "2026-10-17T14:00:01Z", station_name: "Kitchen" }),
      kot({ id: "bar", created_at: "2026-10-17T14:00:00Z", station_name: "Bar" }),
      kot({ id: "bill", kind: "bill", created_at: "2026-10-17T14:05:00Z" }),
    ];
    expect(latestKotBatch(jobs).map((j) => j.id)).toEqual(["bar", "kitchen"]);
  });

  it("groups by created_at so a retried station stays with its send", () => {
    const jobs = [
      kot({ id: "kitchen", station_name: "Kitchen", status: "printed" }),
      // Retry reset queued_at a minute later; created_at is unchanged.
      kot({ id: "bar", station_name: "Bar", queued_at: "2026-10-17T14:01:00Z", created_at: "2026-10-17T14:00:02Z" }),
    ];
    expect(latestKotBatch(jobs).map((j) => j.id)).toEqual(["bar", "kitchen"]);
  });

  it("hides cancelled jobs without falling back to an older send", () => {
    const jobs = [
      kot({ id: "old", created_at: "2026-10-17T13:00:00Z", status: "printed" }),
      kot({ id: "new", status: "cancelled" }),
    ];
    expect(latestKotBatch(jobs)).toEqual([]);
  });

  it("drops other orders' jobs (server without ?order=) and handles no KOTs", () => {
    const jobs = [kot({ id: "mine", order: "o1" }), kot({ id: "theirs", order: "o2" })];
    expect(latestKotBatch(jobs, "o1").map((j) => j.id)).toEqual(["mine"]);
    expect(latestKotBatch([])).toEqual([]);
  });
});

describe("kotBatchActive", () => {
  it("is true while any job is pending or printing", () => {
    expect(kotBatchActive([kot({ status: "printed" }), kot({ status: "printing" })])).toBe(true);
    expect(kotBatchActive([kot({ status: "pending" })])).toBe(true);
    expect(kotBatchActive([kot({ status: "printed" }), kot({ status: "failed" })])).toBe(false);
    expect(kotBatchActive([])).toBe(false);
  });
});

describe("kotChip", () => {
  it("labels KOT number, type and station", () => {
    expect(kotChip(kot({ payload: { kot_type: "new", kot_seq: 3 }, station_name: "Kitchen" }))).toEqual({
      label: "KOT 3 · Kitchen",
      status: "sent",
      error: "",
    });
    expect(kotChip(kot({ payload: { kot_type: "addon", kot_seq: 4, station_name: "Bar" } })).label).toBe(
      "ADD-ON KOT 4 · Bar",
    );
    expect(kotChip(kot({ payload: { kot_type: "cancel", kot_seq: 5 } })).label).toBe("CANCEL KOT 5");
    expect(kotChip(kot({ payload: {} })).label).toBe("KOT");
  });

  it("maps job status to chip status and only keeps the error when failed", () => {
    expect(kotChip(kot({ status: "printing" })).status).toBe("printing");
    expect(kotChip(kot({ status: "printed", error_message: "stale" }))).toMatchObject({
      status: "printed",
      error: "",
    });
    expect(kotChip(kot({ status: "failed", error_message: "Timed out after 15s waiting for printer" }))).toMatchObject({
      status: "failed",
      error: "Timed out after 15s waiting for printer",
    });
    expect(KOT_CHIP_STATUS_TEXT.failed).toBe("Not printed");
    expect(KOT_CHIP_STATUS_TEXT.printed).toBe("Printed");
  });
});
