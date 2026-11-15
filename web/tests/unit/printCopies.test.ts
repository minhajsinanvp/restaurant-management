import { describe, expect, it } from "vitest";

import { copiesAgentWarning, copiesSummary, type PrintCopies } from "@/lib/printing";

const ONE: PrintCopies = { bill: 1, kot: 1, credit_note: 1, z_report: 1, pre_bill: 1 };
const agent = (agent_id: string, agent_version: string, is_online = true) => ({
  agent_id,
  agent_version,
  is_online,
});

describe("copiesSummary", () => {
  it("lists every kind in order", () => {
    expect(copiesSummary({ ...ONE, bill: 2 })).toBe(
      "Bill 2 · KOT 1 · Credit note 1 · Z report 1 · Print bill (pay later) 1",
    );
  });
});

describe("pre-bill copies (2026-11-15)", () => {
  it("never asks for a newer print app: they are separate identical slips", () => {
    expect(copiesAgentWarning([agent("counter", "0.6.0")], { ...ONE, pre_bill: 2 })).toBeNull();
  });
});

describe("copiesAgentWarning", () => {
  it("is quiet when every kind prints once or copies are not set", () => {
    expect(copiesAgentWarning([agent("counter", "0.6.0")], ONE)).toBeNull();
    expect(copiesAgentWarning([agent("counter", "0.6.0")], null)).toBeNull();
  });

  it("names running apps older than 0.7.0 when a kind asks for more copies", () => {
    const warning = copiesAgentWarning(
      [agent("counter", "0.6.0"), agent("kitchen", "0.7.0"), agent("old-mac", "0.5.1", false)],
      { ...ONE, bill: 2 },
    );
    expect(warning).toContain("counter");
    expect(warning).not.toContain("kitchen");
    expect(warning).not.toContain("old-mac"); // offline apps print nothing anyway
    expect(copiesAgentWarning([agent("kitchen", "0.7.0")], { ...ONE, kot: 3 })).toBeNull();
  });

  it("skips a running old app that prints nothing", () => {
    const spare = { ...agent("spare", "0.6.0"), mode: "nothing" };
    expect(copiesAgentWarning([spare], { ...ONE, bill: 2 })).toBeNull();
  });
});
