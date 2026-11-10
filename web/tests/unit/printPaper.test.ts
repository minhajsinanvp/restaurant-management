import { describe, expect, it } from "vitest";

import {
  NOT_CHECKED_TEXT,
  agentPrintsBills,
  capabilityLines,
  connectionText,
  defaultRollLengthM,
  paperLine,
  parseRollLength,
  parseWarnBills,
  posPaperAlert,
  posPaperLabel,
  type PaperState,
  type PrinterCapabilities,
} from "@/lib/printPaper";

const paper = (over: Partial<PaperState>): PaperState => ({
  enabled: true,
  low: false,
  source: null,
  bills_left: 40,
  used_pct: 62,
  roll_length_m: 50,
  roll_started_at: null,
  sensor: "ok",
  ...over,
});

describe("paperLine (Superadmin / Admin live line)", () => {
  it("is null when the warning is off or unknown", () => {
    expect(paperLine(null)).toBeNull();
    expect(paperLine(undefined)).toBeNull();
    expect(paperLine(paper({ enabled: false }))).toBeNull();
  });

  it("shows roll use, bills left and the new roll time", () => {
    expect(paperLine(paper({}))).toEqual({ text: "Roll 62% used · about 40 bills left", tone: "ok" });
    const withRoll = paperLine(paper({ roll_started_at: "2026-11-09T04:42:00Z" }), "Asia/Kolkata");
    expect(withRoll?.text).toMatch(/^Roll 62% used · about 40 bills left · new roll (9 Nov|Nov 9).*10:12/);
    expect(withRoll?.text).not.toContain("2026");
  });

  it("warns when the counter says low", () => {
    expect(paperLine(paper({ low: true, source: "counter", bills_left: 1, used_pct: 98 }))).toEqual({
      text: "Paper low · roll 98% used · about 1 bill left",
      tone: "warn",
    });
  });

  it("names the sensor and paper out", () => {
    expect(paperLine(paper({ low: true, source: "sensor", sensor: "near_end" }))).toEqual({
      text: "Sensor: paper low",
      tone: "warn",
    });
    expect(paperLine(paper({ low: true, source: "sensor", sensor: "out" }))).toEqual({ text: "Paper out", tone: "out" });
  });

  it("says when nothing is counted yet", () => {
    expect(paperLine(paper({ bills_left: null, used_pct: null }))?.text).toBe("Counting paper from the next slip");
    expect(paperLine(paper({ low: true, source: "counter", bills_left: null, used_pct: null }))?.text).toBe("Paper low");
  });
});

describe("posPaperLabel / posPaperAlert (POS pill)", () => {
  it("has the POS wording", () => {
    expect(posPaperLabel(paper({}))).toBeNull();
    expect(posPaperLabel(paper({ low: true, source: "counter", bills_left: 4 }))).toEqual({
      text: "Paper low · about 4 bills left",
      tone: "warn",
    });
    expect(posPaperLabel(paper({ low: true, source: "sensor", sensor: "near_end" }))?.text).toBe(
      "Paper low · change the roll soon",
    );
    expect(posPaperLabel(paper({ low: true, source: "sensor", sensor: "out" }))).toEqual({ text: "Paper out", tone: "out" });
    expect(posPaperLabel(paper({ enabled: false, low: true }))).toBeNull();
  });

  const bills = { is_receipt: true };
  const kot = { is_receipt: false };

  it("only looks at bill printers and picks the worst", () => {
    const kitchen = {
      id: "k", agent_id: "kitchen", routing: "stations", stations: [kot],
      paper: paper({ low: true, source: "sensor" as const, sensor: "out" as const }),
    };
    expect(posPaperAlert([kitchen])).toBeNull();
    const counter = {
      id: "c", agent_id: "counter", device_label: "Counter printer", routing: "stations", stations: [bills],
      paper: paper({ low: true, source: "counter" as const, bills_left: 4 }),
    };
    const other = {
      id: "o", agent_id: "other", routing: "all",
      paper: paper({ low: true, source: "counter" as const, bills_left: 2 }),
    };
    expect(posPaperAlert([kitchen, counter])).toMatchObject({ agentPk: "c", name: "Counter printer", text: "Paper low · about 4 bills left" });
    expect(posPaperAlert([counter, other])?.agentPk).toBe("o");
    expect(posPaperAlert([counter, { ...other, paper: paper({ low: true, source: "sensor", sensor: "out" }) }])).toMatchObject({
      agentPk: "o",
      tone: "out",
    });
    expect(agentPrintsBills({ id: "x", agent_id: "x", routing: "none", stations: [bills] })).toBe(false);
  });
});

describe("capabilityLines (Printer check)", () => {
  const caps = (over: Partial<PrinterCapabilities>): PrinterCapabilities => ({
    checked_at: "2026-11-10T05:00:00Z",
    answers_status: true,
    paper_sensor: "near_end",
    cover_sensor: null,
    cutter: "yes",
    drawer: "no",
    paper_mm: 80,
    connections: [
      { transport: "usb", label: "", address: "" },
      { transport: "network", label: "WiFi", address: "192.168.1.50" },
    ],
    ...over,
  });

  it("asks to run the check when there is none", () => {
    expect(capabilityLines(null)).toEqual([NOT_CHECKED_TEXT]);
    expect(NOT_CHECKED_TEXT).toBe("Not checked yet · open MeelMate Print → Check printer");
  });

  it("puts what was found in plain words", () => {
    expect(capabilityLines(caps({}))).toEqual([
      "Paper-low sensor: yes",
      "Cutter: yes",
      "Cash drawer: none",
      "Paper: 80 mm",
      "Found on: USB, WiFi 192.168.1.50",
    ]);
  });

  it("says not checked for skipped answers", () => {
    expect(
      capabilityLines(
        caps({ paper_sensor: "unknown", cutter: "unknown", drawer: "unknown", paper_mm: null, connections: [], cover_sensor: true }),
      ),
    ).toEqual([
      "Paper-low sensor: not checked",
      "Cutter: not checked",
      "Cash drawer: not checked",
      "Paper: not checked",
      "Cover sensor: yes",
      "Found on: not checked",
    ]);
    expect(capabilityLines(caps({ paper_sensor: "none", cutter: "no", drawer: "yes" })).slice(0, 3)).toEqual([
      "Paper-low sensor: no",
      "Cutter: no",
      "Cash drawer: yes",
    ]);
    expect(capabilityLines(caps({ paper_sensor: "out_only" }))[0]).toBe(
      "Paper-low sensor: not sure (only paper out seen so far)",
    );
  });

  it("labels connections", () => {
    expect(connectionText({ transport: "cups", label: "", address: "" })).toBe("Mac printer");
    expect(connectionText({ transport: "network", label: "LAN 10.0.0.9", address: "10.0.0.9" })).toBe("LAN 10.0.0.9");
  });
});

describe("paper fields", () => {
  it("parses roll length and warn at", () => {
    expect(parseRollLength("")).toBeNull();
    expect(parseRollLength("50")).toBe(50);
    expect(parseRollLength("62,5")).toBe(62.5);
    expect(parseRollLength("4")).toBe("invalid");
    expect(parseRollLength("301")).toBe("invalid");
    expect(parseRollLength("abc")).toBe("invalid");
    expect(parseWarnBills("")).toBe(5);
    expect(parseWarnBills("1")).toBe(1);
    expect(parseWarnBills("50")).toBe(50);
    expect(parseWarnBills("0")).toBe("invalid");
    expect(parseWarnBills("2.5")).toBe("invalid");
  });

  it("defaults the roll by paper", () => {
    expect(defaultRollLengthM(58)).toBe(25);
    expect(defaultRollLengthM(80)).toBe(50);
    expect(defaultRollLengthM(null)).toBe(50);
  });
});
