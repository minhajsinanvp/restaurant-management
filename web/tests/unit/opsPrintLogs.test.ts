import { describe, expect, it } from "vitest";

import {
  LOG_WAIT_MS,
  formatLogSize,
  logAskState,
  opsPrinterTroubleLine,
  printLogFileName,
  printLogReasonLabel,
} from "@/lib/admin/opsPrintLogs";
import type { OpsPrinterTrouble } from "@/lib/admin/opsShops";

const trouble = (over: Partial<OpsPrinterTrouble>): { trouble: OpsPrinterTrouble } => ({
  trouble: {
    kind: "app_silent",
    failed_30m: 28,
    last_error: "",
    since: "2026-11-09T09:44:00Z",
    ...over,
  },
});

describe("opsPrinterTroubleLine", () => {
  it("is null when printing is fine", () => {
    expect(opsPrinterTroubleLine(undefined)).toBeNull();
    expect(opsPrinterTroubleLine({ trouble: null })).toBeNull();
    expect(opsPrinterTroubleLine({})).toBeNull();
  });

  it("says the print app is not answering", () => {
    expect(opsPrinterTroubleLine(trouble({}))).toBe(
      "28 bills not printed in 30 min · print app not answering",
    );
  });

  it("names the printer error when the app is up", () => {
    expect(
      opsPrinterTroubleLine(trouble({ kind: "printer_failing", failed_30m: 3, last_error: "Out of paper" })),
    ).toBe("3 bills not printed in 30 min · printer: Out of paper");
    expect(opsPrinterTroubleLine(trouble({ kind: "printer_failing", failed_30m: 1, last_error: " " }))).toBe(
      "1 bill not printed in 30 min · printer not printing",
    );
  });

  it("says the app restarted after a freeze", () => {
    expect(opsPrinterTroubleLine(trouble({ kind: "app_restarted", failed_30m: 0 }))).toBe(
      "Print app restarted after a freeze today",
    );
    expect(opsPrinterTroubleLine(trouble({ kind: "app_restarted", failed_30m: 2 }))).toBe(
      "Print app restarted after a freeze today · 2 bills not printed in 30 min",
    );
  });
});

describe("printLogReasonLabel", () => {
  it("puts each reason in plain words", () => {
    expect(printLogReasonLabel("requested")).toBe("You asked");
    expect(printLogReasonLabel("restarted_after_freeze")).toBe("Restarted after a freeze");
    expect(printLogReasonLabel("crash")).toBe("Crashed");
  });

  it("falls back for an unknown reason", () => {
    expect(printLogReasonLabel("something_new")).toBe("Log");
    expect(printLogReasonLabel(undefined)).toBe("Log");
  });
});

describe("formatLogSize", () => {
  it("shows B, KB and MB", () => {
    expect(formatLogSize(0)).toBe("0 B");
    expect(formatLogSize(812)).toBe("812 B");
    expect(formatLogSize(14 * 1024 + 100)).toBe("14 KB");
    expect(formatLogSize(1.25 * 1024 * 1024)).toBe("1.3 MB");
  });
});

describe("logAskState", () => {
  const asked = "2026-11-10T10:00:00Z";
  const askedMs = Date.parse(asked);

  it("is idle when nothing is asked", () => {
    expect(logAskState(null, undefined, askedMs)).toBe("idle");
    expect(logAskState(null, askedMs + LOG_WAIT_MS, askedMs)).toBe("idle");
  });

  it("waits for 2 minutes after the ask, then says asked", () => {
    expect(logAskState(asked, askedMs + LOG_WAIT_MS, askedMs + 5_000)).toBe("waiting");
    expect(logAskState(asked, undefined, askedMs + 60_000)).toBe("waiting");
    expect(logAskState(asked, askedMs + LOG_WAIT_MS, askedMs + LOG_WAIT_MS + 1)).toBe("asked");
    expect(logAskState(asked, undefined, askedMs + 10 * 60_000)).toBe("asked");
  });
});

describe("printLogFileName", () => {
  it("is <shop>-<agent>-<yyyy-mm-dd-hhmm>.txt in the shop's time", () => {
    expect(printLogFileName("mazak", "counter-pc", "2026-11-09T09:44:00Z", "Asia/Kolkata")).toBe(
      "mazak-counter-pc-2026-11-09-1514.txt",
    );
  });

  it("keeps the name file-safe", () => {
    expect(printLogFileName("mazak", "Counter PC / USB", "2026-11-09T18:31:00Z", "Asia/Kolkata")).toBe(
      "mazak-Counter-PC-USB-2026-11-10-0001.txt",
    );
  });
});
