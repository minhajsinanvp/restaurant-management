import { describe, expect, it } from "vitest";

import {
  PRINTS_EVERYTHING_LABEL,
  agentPrintsLabels,
  agentPrintsText,
  kotSectionSummary,
  matchMenuItems,
  cleanPaperMm,
  isTicked,
  mergePrinterMapStatus,
  paperFromAppLabel,
  parsePrintTimeout,
  printerMapDirty,
  printerMapDraft,
  printerMapPutBody,
  printerTransportLabel,
  sectionTickKey,
  setPrinterBranch,
  setPrinterDrawerPin,
  setPrinterPaper,
  setPrinterTick,
  setSupplierAllTables,
  setSupplierTable,
  setSupplierTakeaway,
  supplierChoices,
  supplierGaps,
  supplierPickEmpty,
  type PrintAgent,
  type PrinterMap,
  type PrinterMapRow,
} from "@/lib/printing";

const agent = (over: Partial<PrintAgent>): PrintAgent => ({
  id: "a1",
  agent_id: "counter-pc",
  device_label: "",
  transport: "usb",
  os_name: "windows",
  agent_version: "0.7.0",
  printer_status: "online",
  last_seen: null,
  last_poll_at: null,
  is_online: true,
  station_ids: [],
  stations: [],
  declared_stations: [],
  branch_code: "",
  routing: "stations",
  ...over,
});

const row = (over: Partial<PrinterMapRow>): PrinterMapRow => ({
  id: "p1",
  agent_id: "counter-pc",
  device_label: "",
  transport: "usb",
  os_name: "windows",
  agent_version: "0.7.0",
  is_online: true,
  printer_status: "online",
  printer_online: true,
  printer_error: "",
  last_seen: "2026-10-18T07:00:00Z",
  last_poll_at: null,
  meta: {},
  branch_id: "main",
  mode: "set",
  bills: false,
  kot: false,
  cash_drawer: false,
  drawer_pin: 0,
  section_ids: [],
  supplier: false,
  supplier_tables: null,
  supplier_takeaway: true,
  supports_routing: true,
  // agent_version 0.7.0 above: no superadmin paper yet (§ Paper width needs 0.8.0).
  paper_mm: null,
  reported_paper_mm: null,
  supports_paper: false,
  ...over,
});

const MAIN = { id: "main", name: "Main", is_default: true };

function printerMap(printers: PrinterMapRow[], over: Partial<PrinterMap> = {}): PrinterMap {
  return {
    managed: true,
    print_job_timeout_seconds: 15,
    receipt_paper_mm: 80,
    branches: [MAIN],
    categories: [
      { id: "c-juice", name: "Fresh juice", print_station: "juice" },
      { id: "c-meals", name: "Meals", print_station: "" },
    ],
    sections: [{ id: "s-juice", branch_id: "main", code: "juice", name: "Juice counter", category_ids: ["c-juice"] }],
    printers,
    ...over,
  };
}

describe("agentPrintsLabels", () => {
  const receipt = { id: "r", code: "bills", name: "Bills", branch_id: "main", is_receipt: true, is_default_kitchen: false };
  const kitchen = { id: "k", code: "kitchen", name: "Kitchen", branch_id: "main", is_receipt: false, is_default_kitchen: true };
  const juice = { id: "j", code: "juice", name: "Juice counter", branch_id: "main", is_receipt: false, is_default_kitchen: false };

  it("names each tick in plain words", () => {
    const branches = [{ branch_id: "main", cash_drawer_enabled: true }];
    expect(agentPrintsLabels(agent({ stations: [receipt, kitchen, juice] }), branches)).toEqual([
      "Bills",
      "Cash drawer",
      "KOT",
      "KOT: Juice counter",
    ]);
    // Drawer off in that branch → no "Cash drawer".
    expect(agentPrintsLabels(agent({ stations: [receipt] }), [{ branch_id: "main", cash_drawer_enabled: false }])).toEqual([
      "Bills",
    ]);
    // One station that is both bills and kitchen (before the first map save).
    expect(
      agentPrintsLabels(agent({ stations: [{ ...receipt, is_default_kitchen: true }] }), branches),
    ).toEqual(["Bills", "Cash drawer", "KOT"]);
  });

  it("is empty for a printer set to print nothing", () => {
    expect(agentPrintsLabels(agent({ routing: "none" }))).toEqual([]);
    expect(agentPrintsLabels(agent({ prints_nothing: true, stations: [receipt] }))).toEqual([]);
    expect(agentPrintsText(agent({ routing: "none" }))).toBe("Nothing");
  });

  it("names the supplier printer last", () => {
    const supplier = { id: "s", code: "supplier", name: "Supplier", branch_id: "main", is_receipt: false, is_default_kitchen: false, is_supplier: true };
    expect(agentPrintsLabels(agent({ stations: [supplier] }))).toEqual(["Supplier"]);
    expect(agentPrintsText(agent({ stations: [supplier, kitchen] }))).toBe("KOT, Supplier");
  });

  it("says everything for a printer never set up", () => {
    expect(agentPrintsLabels(agent({ routing: "all" }))).toEqual([PRINTS_EVERYTHING_LABEL]);
    expect(agentPrintsText(agent({ routing: "all" }))).toBe("Everything (not set up yet)");
    expect(agentPrintsText(agent({ stations: [kitchen, juice] }))).toBe("KOT, KOT: Juice counter");
  });
});

describe("printerTransportLabel", () => {
  it("uses short plain names", () => {
    expect(printerTransportLabel("usb")).toBe("USB");
    expect(printerTransportLabel("network")).toBe("LAN");
    expect(printerTransportLabel("Bluetooth")).toBe("Bluetooth");
    expect(printerTransportLabel("serial")).toBe("serial");
    expect(printerTransportLabel("")).toBe("");
  });
});

describe("parsePrintTimeout", () => {
  it("accepts whole seconds from 5 to 600", () => {
    expect(parsePrintTimeout("15")).toBe(15);
    expect(parsePrintTimeout(" 600 ")).toBe(600);
    expect(parsePrintTimeout("4")).toBeNull();
    expect(parsePrintTimeout("601")).toBeNull();
    expect(parsePrintTimeout("7.5")).toBeNull();
    expect(parsePrintTimeout("")).toBeNull();
  });
});

describe("setPrinterTick", () => {
  const counter = row({ id: "p1", agent_id: "counter-pc", bills: true, cash_drawer: true });
  const kitchen = row({ id: "p2", agent_id: "kitchen-pc", kot: true });
  const rows = [counter, kitchen];

  it("moves Bills to the ticked printer and takes the drawer off the old one", () => {
    const { draft, movedFrom } = setPrinterTick(rows, printerMapDraft(rows), "p2", "bills", true);
    expect(movedFrom).toEqual(["counter-pc"]);
    expect(draft.p2).toMatchObject({ bills: true, kot: true, cash_drawer: false });
    expect(draft.p1).toMatchObject({ bills: false, cash_drawer: false });
  });

  it("moves KOT and sections only inside one branch", () => {
    const beach = row({ id: "p3", agent_id: "beach-pc", branch_id: "beach", kot: true });
    const all = [...rows, beach];
    const { draft, movedFrom } = setPrinterTick(all, printerMapDraft(all), "p1", "kot", true);
    expect(movedFrom).toEqual(["kitchen-pc"]);
    expect(draft.p2.kot).toBe(false);
    expect(draft.p3.kot).toBe(true);

    const juice = sectionTickKey("s-juice");
    const step1 = setPrinterTick(all, draft, "p2", juice, true);
    expect(step1.movedFrom).toEqual([]);
    const step2 = setPrinterTick(all, step1.draft, "p1", juice, true);
    expect(step2.movedFrom).toEqual(["kitchen-pc"]);
    expect(isTicked(step2.draft.p1, juice)).toBe(true);
    expect(isTicked(step2.draft.p2, juice)).toBe(false);
  });

  it("unticking Bills clears Cash drawer; Cash drawer needs Bills", () => {
    const off = setPrinterTick(rows, printerMapDraft(rows), "p1", "bills", false);
    expect(off.draft.p1).toMatchObject({ bills: false, cash_drawer: false });
    expect(off.movedFrom).toEqual([]);
    const drawer = setPrinterTick(rows, off.draft, "p1", "cash_drawer", true);
    expect(drawer.draft.p1.cash_drawer).toBe(false);
    const again = setPrinterTick(rows, setPrinterTick(rows, off.draft, "p1", "bills", true).draft, "p1", "cash_drawer", true);
    expect(again.draft.p1).toMatchObject({ bills: true, cash_drawer: true });
  });

  it("does not change the input draft", () => {
    const draft = printerMapDraft(rows);
    setPrinterTick(rows, draft, "p2", "bills", true);
    expect(draft.p1.bills).toBe(true);
    expect(draft.p2.bills).toBe(false);
  });
});

describe("setPrinterBranch", () => {
  it("drops the old branch's sections and takes Bills / KOT over in the new branch", () => {
    const counter = row({ id: "p1", agent_id: "counter-pc", bills: true, section_ids: ["s-juice"] });
    const beach = row({ id: "p2", agent_id: "beach-pc", branch_id: "beach", bills: true, kot: true });
    const rows = [counter, beach];
    const sections = [
      { id: "s-juice", branch_id: "main" },
      { id: "s-bar", branch_id: "beach" },
    ];
    const { draft, movedFrom } = setPrinterBranch(rows, printerMapDraft(rows), "p1", "beach", sections);
    expect(draft.p1).toMatchObject({ branch_id: "beach", bills: true, section_ids: [] });
    expect(draft.p2).toMatchObject({ bills: false, kot: true });
    expect(movedFrom).toEqual(["beach-pc"]);
  });
});

describe("printerMapDirty / printerMapPutBody", () => {
  const counter = row({ id: "p1", agent_id: "counter-pc", bills: true, cash_drawer: true, drawer_pin: 1 });
  const kitchen = row({ id: "p2", agent_id: "kitchen-pc", kot: true, mode: "default" });

  it("is clean for the map as loaded and dirty after a tick", () => {
    const map = printerMap([counter, kitchen]);
    const draft = printerMapDraft(map.printers);
    expect(printerMapDirty(map, draft)).toBe(false);
    const changed = setPrinterTick(map.printers, draft, "p2", sectionTickKey("s-juice"), true).draft;
    expect(printerMapDirty(map, changed)).toBe(true);
    // The drawer pin only counts while the drawer is ticked.
    expect(printerMapDirty(map, setPrinterDrawerPin(map.printers, draft, "p1", 0))).toBe(true);
    const noDrawer = printerMap([row({ id: "p1", bills: true, drawer_pin: 0 })]);
    expect(printerMapDirty(noDrawer, setPrinterDrawerPin(noDrawer.printers, printerMapDraft(noDrawer.printers), "p1", 1))).toBe(
      false,
    );
  });

  it("builds the whole map for PUT, unchanged when nothing was edited", () => {
    const map = printerMap([counter, kitchen]);
    expect(printerMapPutBody(map, printerMapDraft(map.printers), 20)).toEqual({
      printers: [
        { id: "p1", branch_id: "main", bills: true, kot: false, cash_drawer: true, drawer_pin: 1, section_ids: [], supplier: false, paper_mm: null },
        { id: "p2", branch_id: "main", bills: false, kot: true, cash_drawer: false, drawer_pin: 0, section_ids: [], supplier: false, paper_mm: null },
      ],
      print_job_timeout_seconds: 20,
    });
    expect(printerMapPutBody(map, {})).toEqual({
      printers: expect.arrayContaining([expect.objectContaining({ id: "p1", bills: true })]),
    });
  });

  it("leaves out deleted sections and printers that left the map", () => {
    const map = printerMap([counter], { sections: [] });
    const draft = {
      ...printerMapDraft([counter]),
      p1: { ...printerMapDraft([counter]).p1, section_ids: ["s-gone"] },
      gone: {
        branch_id: "main",
        bills: false,
        kot: true,
        cash_drawer: false,
        drawer_pin: 0 as const,
        section_ids: [],
        supplier: false,
        supplier_tables: null,
        supplier_takeaway: true,
        paper_mm: null,
        paper_low_enabled: true,
        roll_length_text: "",
        warn_bills_text: "5",
        backup_route_enabled: false,
        backup_route_key: "",
        backup_printer_id: "",
        self_check_enabled: true,
        kot_buzzer: false,
        reprint_last_enabled: true,
      },
    };
    const body = printerMapPutBody(map, draft);
    expect(body.printers.map((p) => p.id)).toEqual(["p1"]);
    expect(body.printers[0].section_ids).toEqual([]);
    expect(body).not.toHaveProperty("print_job_timeout_seconds");
  });
});

describe("mergePrinterMapStatus", () => {
  it("refreshes live status but keeps ticks and card order while editing", () => {
    const prev = printerMap([
      row({ id: "p1", agent_id: "counter-pc", bills: true, is_online: true }),
      row({ id: "p2", agent_id: "kitchen-pc", kot: true, is_online: true }),
      row({ id: "p9", agent_id: "old-mac", is_online: false }),
    ]);
    const next = printerMap(
      [
        row({ id: "p2", agent_id: "kitchen-pc", kot: false, bills: true, is_online: false, printer_error: "Paper out" }),
        row({ id: "p1", agent_id: "counter-pc", bills: false, last_seen: "2026-10-18T08:00:00Z" }),
        row({ id: "p5", agent_id: "new-pc", mode: "nothing" }),
      ],
      { print_job_timeout_seconds: 30 },
    );
    const merged = mergePrinterMapStatus(prev, next);
    expect(merged.printers.map((p) => p.id)).toEqual(["p1", "p2", "p5"]);
    expect(merged.printers[0]).toMatchObject({ bills: true, last_seen: "2026-10-18T08:00:00Z" });
    expect(merged.printers[1]).toMatchObject({ kot: true, bills: false, is_online: false, printer_error: "Paper out" });
    expect(merged.printers[2].mode).toBe("nothing");
    expect(merged.print_job_timeout_seconds).toBe(30);
  });
});

describe("paper width (§ Paper width)", () => {
  const app08 = { agent_version: "0.8.0", supports_paper: true } as const;

  it("labels the print app's own paper with what it reported", () => {
    expect(paperFromAppLabel(58)).toBe("From the print app (58 mm)");
    expect(paperFromAppLabel(80)).toBe("From the print app (80 mm)");
    expect(paperFromAppLabel(null)).toBe("From the print app");
    expect(paperFromAppLabel("58")).toBe("From the print app");
    expect(cleanPaperMm(72)).toBeNull();
    expect(cleanPaperMm(80)).toBe(80);
  });

  it("is part of the draft: dirty when changed, clean when set back", () => {
    const map = printerMap([row({ id: "p1", bills: true, ...app08, paper_mm: 80 })]);
    const draft = printerMapDraft(map.printers);
    expect(draft.p1.paper_mm).toBe(80);
    const to58 = setPrinterPaper(map.printers, draft, "p1", 58);
    expect(printerMapDirty(map, to58)).toBe(true);
    expect(draft.p1.paper_mm).toBe(80); // input draft untouched
    expect(printerMapDirty(map, setPrinterPaper(map.printers, to58, "p1", 80))).toBe(false);
    const fromApp = setPrinterPaper(map.printers, draft, "p1", null);
    expect(printerMapDirty(map, fromApp)).toBe(true);
    // Ticks and branch moves keep the paper.
    const ticked = setPrinterTick(map.printers, to58, "p1", "kot", true).draft;
    expect(ticked.p1.paper_mm).toBe(58);
  });

  it("is sent for every app, whatever its version, plus the shop's browser paper", () => {
    const map = printerMap([
      row({ id: "p1", agent_id: "counter-pc", bills: true, ...app08, reported_paper_mm: 58 }),
      row({ id: "p2", agent_id: "old-pc", kot: true, paper_mm: 80 }),
    ]);
    let draft = setPrinterPaper(map.printers, printerMapDraft(map.printers), "p1", 58);
    draft = setPrinterPaper(map.printers, draft, "p2", 58);
    const body = printerMapPutBody(map, draft, 15, 58);
    expect(body.printers[0]).toMatchObject({ id: "p1", paper_mm: 58 });
    expect(body.printers[1]).toMatchObject({ id: "p2", paper_mm: 58 }); // older app: browser bills use it now
    expect(body.receipt_paper_mm).toBe(58);
    const asLoaded = printerMapPutBody(map, printerMapDraft(map.printers));
    expect(asLoaded.printers.map((p) => p.paper_mm)).toEqual([null, 80]);
    expect(asLoaded).not.toHaveProperty("receipt_paper_mm");
  });

  it("keeps the unsaved paper while a poll refreshes what the app reports", () => {
    const prev = printerMap([row({ id: "p1", ...app08, paper_mm: null })]);
    const next = printerMap([row({ id: "p1", ...app08, paper_mm: 80, reported_paper_mm: 58 })]);
    const merged = mergePrinterMapStatus(prev, next);
    expect(merged.printers[0]).toMatchObject({ paper_mm: null, reported_paper_mm: 58, supports_paper: true });
  });

  it("ignores junk from the server", () => {
    const junk = row({ id: "p1", paper_mm: 72 as unknown as 58 });
    expect(printerMapDraft([junk]).p1.paper_mm).toBeNull();
  });
});

describe("Supplier tick (§ Supplier printer)", () => {
  const counter = row({ id: "p1", agent_id: "counter-pc", bills: true, kot: true });
  const pass1 = row({ id: "p2", agent_id: "pass-pc" });
  const pass2 = row({ id: "p3", agent_id: "pass-2" });

  it("stays on every printer that ticks it: nothing moves", () => {
    const map = printerMap([counter, pass1, pass2]);
    let draft = printerMapDraft(map.printers);
    const first = setPrinterTick(map.printers, draft, "p2", "supplier", true);
    draft = first.draft;
    const second = setPrinterTick(map.printers, draft, "p3", "supplier", true);
    expect(first.movedFrom).toEqual([]);
    expect(second.movedFrom).toEqual([]);
    expect(isTicked(second.draft.p2, "supplier")).toBe(true);
    expect(isTicked(second.draft.p3, "supplier")).toBe(true);
    // Ticking KOT on a supplier printer still takes KOT off the counter.
    const kot = setPrinterTick(map.printers, second.draft, "p2", "kot", true);
    expect(kot.draft.p1.kot).toBe(false);
    expect(kot.draft.p2.supplier).toBe(true);
  });

  it("is dirty when changed and sent in the PUT body", () => {
    const map = printerMap([counter, pass1]);
    const draft = setPrinterTick(map.printers, printerMapDraft(map.printers), "p2", "supplier", true).draft;
    expect(printerMapDirty(map, draft)).toBe(true);
    const body = printerMapPutBody(map, draft);
    expect(body.printers.map((p) => [p.id, p.supplier])).toEqual([
      ["p1", false],
      ["p2", true],
    ]);
  });

  it("moves with the printer to another branch and survives a status poll", () => {
    const map = printerMap([row({ id: "p2", supplier: true })], {
      branches: [MAIN, { id: "b2", name: "Beach", is_default: false }],
    });
    const moved = setPrinterBranch(map.printers, printerMapDraft(map.printers), "p2", "b2", map.sections);
    expect(moved.draft.p2.supplier).toBe(true);
    const polled = mergePrinterMapStatus(map, printerMap([row({ id: "p2", supplier: false })]));
    expect(polled.printers[0].supplier).toBe(true);
  });

  it("an older server with no supplier field reads as off", () => {
    const old = { ...row({ id: "p9" }) } as Partial<PrinterMapRow>;
    delete old.supplier;
    const draft = printerMapDraft([old as PrinterMapRow]);
    expect(draft.p9.supplier).toBe(false);
  });
});

describe("Supplier tables (§ Supplier printer → Tables)", () => {
  const tables = [
    { id: "t1", branch_id: "main", name: "T1" },
    { id: "t2", branch_id: "main", name: "T2" },
    { id: "b1", branch_id: "b2", name: "B1" },
  ];
  const pass1 = row({ id: "p1", agent_id: "pass-1", supplier: true });
  const pass2 = row({ id: "p2", agent_id: "pass-2", supplier: true });

  it("picks tables and takeaway, sends them only with Supplier, in table order", () => {
    const map = printerMap([pass1, pass2], { tables });
    let draft = printerMapDraft(map.printers);
    expect(supplierGaps(map, draft, "main")).toBeNull(); // both on all tables
    draft = setSupplierAllTables(map.printers, draft, "p1", false);
    draft = setSupplierTable(map.printers, draft, "p1", "t2", true);
    draft = setSupplierTable(map.printers, draft, "p1", "t1", true);
    draft = setSupplierTable(map.printers, draft, "p1", "b1", true); // another branch: dropped
    draft = setSupplierTakeaway(map.printers, draft, "p1", false);
    expect(printerMapDirty(map, draft)).toBe(true);
    const body = printerMapPutBody(map, draft);
    expect(body.printers[0]).toMatchObject({ supplier: true, supplier_tables: ["t1", "t2"], supplier_takeaway: false });
    expect(body.printers[1]).toMatchObject({ supplier: true, supplier_tables: null, supplier_takeaway: true });
    const plain = printerMapPutBody(printerMap([row({ id: "p3" })], { tables }), {});
    expect(plain.printers[0]).not.toHaveProperty("supplier_tables");
  });

  it("warns about tables and takeaway no supplier printer takes", () => {
    const map = printerMap([pass1, pass2], { tables });
    let draft = printerMapDraft(map.printers);
    draft = setSupplierAllTables(map.printers, draft, "p1", false);
    draft = setSupplierTable(map.printers, draft, "p1", "t1", true);
    draft = setSupplierTakeaway(map.printers, draft, "p1", false);
    expect(supplierGaps(map, draft, "main")).toBeNull(); // p2 still takes all
    draft = setSupplierAllTables(map.printers, draft, "p2", false);
    expect(supplierGaps(map, draft, "main")).toEqual({ tables: ["T2"], takeaway: false });
    draft = setSupplierTakeaway(map.printers, draft, "p2", false);
    expect(supplierGaps(map, draft, "main")).toEqual({ tables: ["T2"], takeaway: true });
    expect(supplierPickEmpty(draft.p2)).toBe(true);
    expect(supplierPickEmpty(draft.p1)).toBe(false);
    expect(supplierGaps(map, draft, "b2")).toBeNull(); // no supplier printer there
  });

  it("goes back to all tables when the printer moves branch, and keeps picks while polling", () => {
    const picked = row({ id: "p1", supplier: true, supplier_tables: ["t1"], supplier_takeaway: false });
    const map = printerMap([picked], { tables, branches: [MAIN, { id: "b2", name: "Beach", is_default: false }] });
    const moved = setPrinterBranch(map.printers, printerMapDraft(map.printers), "p1", "b2", map.sections);
    expect([moved.draft.p1.supplier_tables, moved.draft.p1.supplier_takeaway]).toEqual([null, true]);
    const polled = mergePrinterMapStatus(map, printerMap([row({ id: "p1", supplier: true })], { tables }));
    expect([polled.printers[0].supplier_tables, polled.printers[0].supplier_takeaway]).toEqual([["t1"], false]);
  });
});

describe("Supplier slip choices (§ Supplier printer → Shop choices)", () => {
  it("reads the shop's choices, defaulting for an older server", () => {
    expect(supplierChoices({})).toEqual({ addon: "new_items", cancel: "small" });
    expect(supplierChoices({ supplier_addon: "full_order", supplier_cancel: "full_order" })).toEqual({
      addon: "full_order",
      cancel: "full_order",
    });
    expect(supplierChoices({ supplier_cancel: "none" }).cancel).toBe("none");
  });

  it("sends them with the map only when given", () => {
    const map = printerMap([row({ id: "p1", supplier: true })]);
    expect(printerMapPutBody(map, {})).not.toHaveProperty("supplier_addon");
    expect(printerMapPutBody(map, {}, 15, 80, { addon: "full_order", cancel: "small" })).toMatchObject({
      supplier_addon: "full_order",
      supplier_cancel: "small",
      print_job_timeout_seconds: 15,
      receipt_paper_mm: 80,
    });
  });
});

describe("KOT section single items (slice 4)", () => {
  const categories = [
    { id: "c-juice", name: "Fresh juice" },
    { id: "c-shake", name: "Shakes" },
  ];
  const items = [
    { id: "i-tea", name: "Masala Tea", category_id: "c-hot", print_station: "" },
    { id: "i-ice", name: "Iced tea", category_id: "c-juice", print_station: "" },
    { id: "i-soda", name: "Lime soda", category_id: "c-juice", print_station: "" },
  ];

  it("sums up categories then items", () => {
    expect(kotSectionSummary({ category_ids: ["c-juice", "c-shake"], item_ids: ["i-tea"] }, categories, items)).toBe(
      "Fresh juice, Shakes + Masala Tea",
    );
    expect(kotSectionSummary({ category_ids: [], item_ids: ["i-tea", "i-soda"] }, categories, items)).toBe(
      "Masala Tea, Lime soda",
    );
    expect(kotSectionSummary({ category_ids: ["c-juice"] }, categories)).toBe("Fresh juice");
    expect(kotSectionSummary({ category_ids: [], item_ids: [] }, categories, items)).toBe("");
  });

  it("finds items by any part of the name, none for an empty search", () => {
    expect(matchMenuItems(items, "TEA").map((i) => i.id)).toEqual(["i-tea", "i-ice"]);
    expect(matchMenuItems(items, "  ")).toEqual([]);
    expect(matchMenuItems(items, "a", 2)).toHaveLength(2);
  });
});
