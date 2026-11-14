import { describe, expect, it } from "vitest";

import {
  mergePrinterMapStatus,
  paperLowDraftError,
  printerMapDirty,
  printerMapDraft,
  printerMapPutBody,
  setPrinterFeatures,
  setPrinterPaperLow,
  type PrinterMap,
  type PrinterMapRow,
} from "@/lib/printing";

const row = (over: Partial<PrinterMapRow>): PrinterMapRow => ({
  id: "p1",
  agent_id: "counter-pc",
  device_label: "",
  transport: "usb",
  os_name: "windows",
  agent_version: "1.2.6",
  is_online: true,
  printer_status: "online",
  printer_online: true,
  printer_error: "",
  last_seen: null,
  last_poll_at: null,
  meta: {},
  branch_id: "main",
  mode: "set",
  bills: true,
  kot: false,
  cash_drawer: false,
  drawer_pin: 0,
  section_ids: [],
  supplier: false,
  supplier_tables: null,
  supplier_takeaway: true,
  supports_routing: true,
  paper_mm: 80,
  reported_paper_mm: 80,
  supports_paper: true,
  paper_low_enabled: true,
  roll_length_m: null,
  paper_low_bills: 5,
  ...over,
});

const map = (printers: PrinterMapRow[]): PrinterMap => ({
  managed: true,
  print_job_timeout_seconds: 15,
  receipt_paper_mm: 80,
  branches: [{ id: "main", name: "Main", is_default: true }],
  categories: [],
  sections: [],
  printers,
});

describe("printer map: paper low fields", () => {
  it("sends the 3 paper low fields on every row the server knows them for", () => {
    const m = map([row({ roll_length_m: "50.00", paper_low_bills: 8 }), row({ id: "p2", agent_id: "kitchen", paper_low_enabled: false })]);
    const body = printerMapPutBody(m, printerMapDraft(m.printers));
    expect(body.printers[0]).toMatchObject({ paper_low_enabled: true, roll_length_m: 50, paper_low_bills: 8 });
    expect(body.printers[1]).toMatchObject({ paper_low_enabled: false, roll_length_m: null, paper_low_bills: 5 });
  });

  it("leaves them out for an older server that does not send them", () => {
    const m = map([row({ paper_low_enabled: undefined, roll_length_m: undefined, paper_low_bills: undefined })]);
    const body = printerMapPutBody(m, printerMapDraft(m.printers));
    expect(body.printers[0]).not.toHaveProperty("paper_low_enabled");
    expect(body.printers[0]).not.toHaveProperty("roll_length_m");
    expect(body.printers[0]).not.toHaveProperty("paper_low_bills");
  });

  it("marks the map dirty on a change, saves the typed values, and catches bad ones", () => {
    const m = map([row({})]);
    const draft = printerMapDraft(m.printers);
    expect(printerMapDirty(m, draft)).toBe(false);
    // "50" and "50.0" are the same roll.
    expect(printerMapDirty(m, setPrinterPaperLow(m.printers, draft, "p1", { warn_bills_text: "05" }))).toBe(false);

    const edited = setPrinterPaperLow(m.printers, draft, "p1", {
      paper_low_enabled: false,
      roll_length_text: "62.5",
      warn_bills_text: "10",
    });
    expect(printerMapDirty(m, edited)).toBe(true);
    expect(printerMapPutBody(m, edited).printers[0]).toMatchObject({
      paper_low_enabled: false,
      roll_length_m: 62.5,
      paper_low_bills: 10,
    });
    expect(paperLowDraftError(m.printers, edited)).toBeNull();

    const badRoll = setPrinterPaperLow(m.printers, draft, "p1", { roll_length_text: "2" });
    expect(paperLowDraftError(m.printers, badRoll)).toMatchObject({ field: "roll" });
    const badWarn = setPrinterPaperLow(m.printers, draft, "p1", { warn_bills_text: "51" });
    expect(paperLowDraftError(m.printers, badWarn)).toMatchObject({ field: "warn" });
    // Empty roll = default, saved as null.
    const cleared = setPrinterPaperLow(
      map([row({ roll_length_m: 40 })]).printers,
      printerMapDraft([row({ roll_length_m: 40 })]),
      "p1",
      { roll_length_text: "" },
    );
    expect(printerMapPutBody(map([row({ roll_length_m: 40 })]), cleared).printers[0].roll_length_m).toBeNull();
  });

  it("keeps the saved paper low fields while a poll refreshes live status", () => {
    const prev = map([row({ paper_low_bills: 8 })]);
    const next = map([row({ paper_low_bills: 3, is_online: false })]);
    const merged = mergePrinterMapStatus(prev, next);
    expect(merged.printers[0].paper_low_bills).toBe(8);
    expect(merged.printers[0].is_online).toBe(false);
  });
});

describe("printer map: 1.2.7 switches", () => {
  const featured = (over: Partial<PrinterMapRow>) =>
    row({
      backup_route_enabled: false,
      backup_route: null,
      backup_printer_id: null,
      self_check_enabled: true,
      kot_buzzer: false,
      reprint_last_enabled: true,
      ...over,
    });

  it("saves the switches with the map, never the printer itself as backup", () => {
    const m = map([featured({}), featured({ id: "p2", agent_id: "kitchen" })]);
    const draft = printerMapDraft(m.printers);
    expect(printerMapDirty(m, draft)).toBe(false);
    const edited = setPrinterFeatures(m.printers, draft, "p1", {
      backup_route_enabled: true,
      backup_route_key: "192.168.1.50:9100",
      backup_printer_id: "p2",
      self_check_enabled: false,
      kot_buzzer: true,
      reprint_last_enabled: false,
    });
    expect(printerMapDirty(m, edited)).toBe(true);
    expect(printerMapPutBody(m, edited).printers[0]).toMatchObject({
      backup_route_enabled: true,
      backup_route: { transport: "network", host: "192.168.1.50", port: 9100 },
      backup_printer_id: "p2",
      self_check_enabled: false,
      kot_buzzer: true,
      reprint_last_enabled: false,
    });
    const self = setPrinterFeatures(m.printers, draft, "p1", { backup_printer_id: "p1" });
    expect(printerMapPutBody(m, self).printers[0].backup_printer_id).toBeNull();
    // On with no route picked → off.
    const noRoute = setPrinterFeatures(m.printers, draft, "p1", { backup_route_enabled: true });
    expect(printerMapPutBody(m, noRoute).printers[0]).toMatchObject({ backup_route_enabled: false, backup_route: null });
  });

  it("leaves them out for an older server, and keeps them through a poll", () => {
    const old = map([row({})]);
    expect(printerMapPutBody(old, printerMapDraft(old.printers)).printers[0]).not.toHaveProperty("kot_buzzer");
    const merged = mergePrinterMapStatus(map([featured({ kot_buzzer: true })]), map([featured({ kot_buzzer: false })]));
    expect(merged.printers[0].kot_buzzer).toBe(true);
  });
});
