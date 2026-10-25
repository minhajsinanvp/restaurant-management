import { describe, expect, it } from "vitest";

import { printerConnectionLabel, printerDisplayName, printerGroups } from "@/lib/printing";

const row = (over: Record<string, unknown>) => ({
  agent_id: "counter-pc",
  device_label: "",
  os_name: "windows",
  agent_version: "1.0.0",
  meta: {} as Record<string, unknown>,
  ...over,
});

describe("printer card helpers (Superadmin printers like the print app)", () => {
  it("names a printer as the app does, not with old generic labels", () => {
    expect(printerDisplayName(row({ device_label: "Kitchen printer" }))).toBe("Kitchen printer");
    for (const label of ["", "foodchow-auto", "usb-printer", "192.168.1.50:9100"]) {
      expect(printerDisplayName(row({ device_label: label }))).toBe("counter-pc");
    }
    expect(printerDisplayName(row({ device_label: "BlueTooth Printer" }))).toBe("BlueTooth Printer");
  });

  it("labels connections, including Mac and Windows printers", () => {
    expect(printerConnectionLabel("cups")).toBe("Mac printer");
    expect(printerConnectionLabel("windows")).toBe("Windows printer");
    expect(printerConnectionLabel("network")).toBe("LAN");
    expect(printerConnectionLabel("bluetooth")).toBe("Bluetooth");
  });

  it("groups by computer in list order, older apps last; flat when nobody says", () => {
    const rows = [
      row({ agent_id: "a", meta: { computer: "Counter-PC" } }),
      row({ agent_id: "old", agent_version: "0.7.0" }),
      row({ agent_id: "b", os_name: "darwin", meta: { computer: "Kitchen-Mac" } }),
      row({ agent_id: "c", meta: { computer: "Counter-PC" } }),
    ];
    const groups = printerGroups(rows);
    expect(groups.map((g) => [g.title, g.rows.map((r) => r.agent_id)])).toEqual([
      ["Counter-PC · Windows · MeelMate Print 1.0.0", ["a", "c"]],
      ["Kitchen-Mac · Mac · MeelMate Print 1.0.0", ["b"]],
      ["Older print apps", ["old"]],
    ]);
    const flat = printerGroups([row({}), row({ agent_id: "x" })]);
    expect(flat).toHaveLength(1);
    expect(flat[0].title).toBe("");
  });
});
