import { normalizeCatalog, type ModuleCatalog } from "@/lib/admin/planModules";

// Fixture = GET /ops/modules/ as in docs/v2/types/plan-modules.md § Catalog / Presets.
export const ROWS: [string, string, string, string[], boolean, string?][] = [
  ["core", "catalog.menu", "Menu", [], true, "Menu items are kept, only hidden."],
  ["core", "billing.pos", "POS billing", ["catalog.menu"], true],
  ["core", "billing.bills", "Bills and refunds", ["billing.pos"], true],
  ["core", "reports.sales", "Reports", ["billing.pos"], true],
  ["core", "core.staff", "Staff", [], true, "Existing staff logins keep working."],
  ["core", "settings.shop_profile", "Shop profile", [], true],
  ["core", "settings.tax", "Tax (GST)", [], true, "New bills print as Bill of supply with no GST."],
  ["restaurant", "tables.floor", "Tables", ["billing.pos"], false],
  ["restaurant", "tables.reservations", "Reservations", ["tables.floor"], false],
  ["restaurant", "orders.kds", "Kitchen screen", ["billing.pos"], false, "KOT still prints if Printers is on."],
  ["restaurant", "hardware.print", "Printers", ["billing.pos"], false, "Bills still print from the browser."],
  ["restaurant", "billing.day_close", "Day close", ["billing.pos"], false],
  ["stock", "inventory.stock", "Stock", ["catalog.menu"], false],
  ["stock", "inventory.purchasing", "Purchasing", ["inventory.stock"], false],
  ["stock", "inventory.waste", "Waste", ["inventory.stock"], false],
  ["stock", "inventory.transfers", "Transfers", ["inventory.stock", "tenant.branches"], false],
  ["stock", "inventory.production", "Production vs Sales", ["inventory.stock"], false],
  ["team", "staff.shifts", "Shifts", ["core.staff"], false],
  ["team", "hr.biometric", "Attendance machine", ["core.staff"], false],
  ["team", "hr.payroll", "Payroll", ["core.staff"], false],
  ["business", "tenant.branches", "Branches", [], false],
  ["business", "reports.audit", "Audit log", [], false],
  ["business", "expenses.book", "Expenses", ["billing.pos"], false],
];

export const ALL = ROWS.map((r) => r[1]);
export const CORE = ROWS.filter((r) => r[4]).map((r) => r[1]);

export const CAT: ModuleCatalog = normalizeCatalog({
  catalog: ROWS.map(([area, key, label, depends_on, core, note]) => ({
    key,
    label,
    area,
    core,
    depends_on,
    affects: [`Admin › ${label}`],
    note: note ?? "",
  })),
  areas: [
    { key: "core", label: "Core: basic shop" },
    { key: "restaurant", label: "Restaurant" },
    { key: "stock", label: "Stock" },
    { key: "team", label: "Team" },
    { key: "business", label: "Business" },
  ],
  presets: {
    basic: CORE,
    counter: [...CORE, "hardware.print", "billing.day_close", "staff.shifts", "reports.audit"],
    restaurant: [...CORE, "tables.floor", "orders.kds", "hardware.print", "billing.day_close"],
    everything: ALL,
  },
  preset_labels: {
    basic: "Basic",
    counter: "Counter shop",
    restaurant: "Restaurant",
    everything: "Everything",
  },
  default_preset: "basic",
  default_trial_days: 14,
});

