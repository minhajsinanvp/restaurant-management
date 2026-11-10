import { describe, expect, it } from "vitest";

import { preBillSlip, preBillStamp } from "@/lib/pos/preBillSlip";
import {
  backupRouteOptions,
  billLogoFileError,
  formatMetres,
  posPrinterNotice,
  rollsPerWeekText,
  routeFromKey,
  routeKey,
  selfCheckText,
  setupHeadline,
  setupTodoCount,
  shopSetupChip,
  type PrinterSetup,
} from "@/lib/printSetup";

const setup = (states: ("done" | "todo" | "na")[], allSet = false): PrinterSetup => ({
  all_set: allSet,
  done: states.filter((s) => s !== "todo").length,
  total: states.length,
  steps: states.map((state, i) => ({ key: `s${i}`, label: `Step ${i}`, state, hint: state === "todo" ? "Do it" : "" })),
});

describe("setup checklist", () => {
  it("says All set or Setup N of M · K to do", () => {
    expect(setupHeadline(null)).toBeNull();
    expect(setupHeadline(setup(["done", "na", "done"], true))).toEqual({ text: "All set", allSet: true, pct: 100 });
    const s = setup(["done", "done", "done", "na", "na", "done", "todo", "done", "done"]);
    expect(setupTodoCount(s)).toBe(1);
    expect(setupHeadline(s)).toEqual({ text: "Setup 8 of 9 · 1 to do", allSet: false, pct: 89 });
  });

  it("makes the shop chip from every printer", () => {
    expect(shopSetupChip([])).toBeNull();
    expect(shopSetupChip([null, undefined])).toBeNull();
    expect(shopSetupChip([0, 0])).toEqual({ text: "Printers: all set", allSet: true });
    expect(shopSetupChip([1, null, 1])).toEqual({ text: "Printers: 2 to do", allSet: false });
  });
});

describe("WiFi backup routes", () => {
  it("round-trips host:port with 9100 by default", () => {
    expect(routeKey(null)).toBe("");
    expect(routeKey({ host: "192.168.1.50", port: 9100 })).toBe("192.168.1.50:9100");
    expect(routeFromKey("192.168.1.50")).toEqual({ transport: "network", host: "192.168.1.50", port: 9100 });
    expect(routeFromKey("10.0.0.9:9101")).toEqual({ transport: "network", host: "10.0.0.9", port: 9101 });
    expect(routeFromKey("")).toBeNull();
  });

  it("lists only network connections, plus the saved route", () => {
    const options = backupRouteOptions(
      [
        { transport: "usb", label: "USB", address: "" },
        { transport: "network", label: "WiFi", address: "192.168.1.50" },
        { transport: "network", label: "", address: "192.168.1.50:9100" },
      ],
      { transport: "network", host: "10.0.0.9", port: 9100 },
    );
    expect(options).toEqual([
      { key: "192.168.1.50:9100", label: "WiFi 192.168.1.50" },
      { key: "10.0.0.9:9100", label: "10.0.0.9 (saved)" },
    ]);
    expect(backupRouteOptions([{ transport: "usb", label: "", address: "" }], null)).toEqual([]);
  });
});

describe("morning self-check + printer warning", () => {
  const now = new Date("2026-11-10T06:00:00Z"); // 11:30 am IST

  it("says Today … · OK or the problems", () => {
    const ok = selfCheckText({ at: "2026-11-10T03:32:00Z", ok: true, problems: [] }, "Asia/Kolkata", now);
    expect(ok?.tone).toBe("ok");
    expect(ok?.text).toMatch(/^Today 9:02.*· OK$/i);
    const bad = selfCheckText(
      { at: "2026-11-10T03:32:00Z", ok: false, problems: ["Paper low", "Cover open"] },
      "Asia/Kolkata",
      now,
    );
    expect(bad).toMatchObject({ tone: "warn" });
    expect(bad?.text).toMatch(/· Paper low, Cover open$/);
    expect(selfCheckText({ at: "2026-11-09T03:32:00Z", ok: true, problems: [] }, "Asia/Kolkata", now)?.text).not.toMatch(
      /^Today/,
    );
    expect(selfCheckText(null)).toBeNull();
  });

  it("shows the printer's warning first, then a failed check from the last day", () => {
    const base = { id: "a1", agent_id: "counter", is_online: true, routing: "stations" };
    const t = now.getTime();
    expect(posPrinterNotice([base], t)).toBeNull();
    expect(
      posPrinterNotice(
        [
          { ...base, self_check: { at: "2026-11-10T03:32:00Z", ok: false, problems: ["WiFi backup not reachable"] } },
          { ...base, id: "a2", agent_id: "kitchen", printer_warning: "Cover open" },
        ],
        t,
      ),
    ).toEqual({ text: "Cover open", agentPk: "a2", name: "kitchen", kind: "warning" });
    expect(
      posPrinterNotice([{ ...base, self_check: { at: "2026-11-10T03:32:00Z", ok: false, problems: ["WiFi backup not reachable"] } }], t),
    ).toMatchObject({ text: "Printer check: WiFi backup not reachable", kind: "self_check" });
    // Old check, offline app, print-nothing printer: nothing.
    expect(posPrinterNotice([{ ...base, self_check: { at: "2026-11-08T03:32:00Z", ok: false, problems: ["x"] } }], t)).toBeNull();
    expect(posPrinterNotice([{ ...base, is_online: false, printer_warning: "Cover open" }], t)).toBeNull();
    expect(posPrinterNotice([{ ...base, routing: "none", printer_warning: "Cover open" }], t)).toBeNull();
  });
});

describe("paper use report", () => {
  it("formats metres and rolls a week", () => {
    expect(formatMetres(1.234)).toBe("1.2 m");
    expect(formatMetres(12.6)).toBe("13 m");
    expect(formatMetres(null)).toBe("0.0 m");
    expect(rollsPerWeekText(1.4, 7)).toBe("≈ 1.4 rolls a week");
    expect(rollsPerWeekText(1, 7)).toBe("≈ 1 roll a week");
    expect(rollsPerWeekText(0, 7)).toBe("");
    expect(rollsPerWeekText(2, 14)).toBe("≈ 1 roll a week");
  });
});

describe("bill logo file check", () => {
  it("takes PNG / JPEG up to 300 KB", () => {
    expect(billLogoFileError({ name: "logo.png", type: "image/png", size: 120 * 1024 })).toBeNull();
    expect(billLogoFileError({ name: "logo.jpg", type: "image/jpeg", size: 300 * 1024 })).toBeNull();
    expect(billLogoFileError({ name: "logo.gif", type: "image/gif", size: 1000 })).toBe("Pick a PNG or JPEG picture.");
    expect(billLogoFileError({ name: "big.png", type: "image/png", size: 301 * 1024 })).toBe(
      "This picture is 301 KB. The logo can be up to 300 KB.",
    );
  });
});

describe("backup printer stamp", () => {
  const failed = { id: "j1", status: "failed", error_message: "Printer offline" };

  it("follows the copy on the backup printer", () => {
    expect(preBillSlip({ ...failed, backup_job: null })).toMatchObject({ state: "failed" });
    const sending = preBillSlip({ ...failed, backup_job: { id: "j2", status: "pending", agent_name: "Kitchen printer" } });
    expect(sending).toEqual({ jobId: "j1", state: "sending", error: "", backupName: "Kitchen printer" });
    expect(preBillStamp(sending!)).toEqual({ title: "Printing…", sub: "On Kitchen printer", tone: "sending" });
    const printed = preBillSlip({ ...failed, backup_job: { id: "j2", status: "printed", agent_name: "Kitchen printer" } });
    expect(preBillStamp(printed!)).toEqual({ title: "Printed", sub: "on Kitchen printer", tone: "printed" });
    const copyFailed = preBillSlip({ ...failed, backup_job: { id: "j2", status: "failed", agent_name: "Kitchen printer" } });
    expect(preBillStamp(copyFailed!)).toEqual({ title: "Not printed", sub: "Printer offline", tone: "failed" });
  });
});
