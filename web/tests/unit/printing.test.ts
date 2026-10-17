import { describe, expect, it } from "vitest";

import {
  MODIFIER_AGENT_VERSION,
  modifierAgentWarning,
  printJobKindLabel,
  printJobLabel,
  routingWarnings,
  stationCodeOptions,
  versionAtLeast,
  type PrintAgent,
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
