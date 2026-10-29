// Tax-inclusive menu prices (tax-profile.md § Tax-inclusive prices): switch example text,
// POS bill summary and on-screen receipt wording. Amounts are server values only.
import { afterEach, describe, expect, it } from "vitest";

import { TaxPricingPanel } from "@/components/admin/TaxPricingPanel";
import { BillSummary } from "@/components/pos/BillSummary";
import { ReceiptView } from "@/components/pos/ReceiptView";
import type { Invoice } from "@/lib/pos/types";
import type { Receipt } from "@/lib/receipt";
import { taxPricingExample } from "@/lib/shopProfile";

import { click, flush, mount, type Mounted } from "./renderHelpers";

let mounted: Mounted | undefined;
afterEach(() => {
  mounted?.unmount();
  mounted = undefined;
});

describe("taxPricingExample", () => {
  it("explains both modes with the regime's usual rate (server back-out maths)", () => {
    expect(taxPricingExample({ inclusive: false, regime: "regular", currency: "INR" })).toBe(
      "GST is added on top: a ₹100 item bills ₹105 at 5% GST.",
    );
    // 100 × 2.5 / 105 = 2.38 per half → 4.76
    expect(taxPricingExample({ inclusive: true, regime: "regular", currency: "INR" })).toBe(
      "The customer pays the menu price: a ₹100 item bills ₹100, of which ₹4.76 is 5% GST.",
    );
    // 100 × 9 / 118 = 7.63 per half → 15.26
    expect(taxPricingExample({ inclusive: true, regime: "specified_premises", currency: "INR" })).toContain(
      "₹15.26 is 18% GST",
    );
    expect(taxPricingExample({ inclusive: true, regime: "composition", currency: "INR" })).toMatch(/no GST/);
    expect(taxPricingExample({ inclusive: true, regime: "unregistered", currency: "INR" })).toMatch(/no GST/);
    expect(taxPricingExample({ inclusive: false, regime: "regular", currency: "AED" })).toContain("% tax.");
  });
});

describe("TaxPricingPanel", () => {
  it("saves only its own field and reports the new mode", async () => {
    const sent: unknown[] = [];
    let saved: unknown;
    mounted = mount(TaxPricingPanel, {
      settings: { prices_include_tax: false },
      regime: "regular",
      currency: "INR",
      canEdit: true,
      save: async (body) => {
        sent.push(body);
        return { prices_include_tax: true };
      },
      onSaved: (s) => {
        saved = s;
      },
    });
    const box = mounted.container.querySelector("input[type=checkbox]") as HTMLInputElement;
    expect(box.checked).toBe(false);
    click(box);
    await flush();
    expect(sent).toEqual([{ prices_include_tax: true }]);
    expect(saved).toEqual({ prices_include_tax: true });
    expect(mounted.container.textContent).toContain("take GST out of the menu price");
  });

  it("is read-only for staff who cannot edit settings", () => {
    mounted = mount(TaxPricingPanel, {
      settings: { prices_include_tax: true },
      regime: "regular",
      currency: "INR",
      canEdit: false,
      save: async () => ({}),
      onSaved: () => undefined,
    });
    const box = mounted.container.querySelector("input[type=checkbox]") as HTMLInputElement;
    expect(box.checked).toBe(true);
    expect(box.disabled).toBe(true);
  });
});

const inclusiveInvoice: Invoice = {
  id: "inv1",
  number: "OPEN-abc",
  status: "open",
  subtotal: "220.00",
  discount_amount: "22.00",
  taxable_value: "188.58",
  tax_amount: "9.42",
  cgst_amount: "4.71",
  sgst_amount: "4.71",
  cgst_rate_percent: "2.50",
  sgst_rate_percent: "2.50",
  igst_amount: "0.00",
  total: "198.00",
  currency_code: "INR",
  prices_include_tax: true,
};

describe("BillSummary with GST inside the prices", () => {
  it("labels GST as included, adds nothing and hides the taxable value", () => {
    mounted = mount(BillSummary, { invoice: inclusiveInvoice, amountPaid: 0, amountDue: 198 });
    const rows = [...document.querySelectorAll("li")].map((li) => li.textContent || "");
    expect(rows).toContain("Sub total (incl. GST)₹220.00");
    expect(rows).toContain("Incl. CGST (2.5%)₹4.71");
    expect(rows).toContain("Incl. SGST (2.5%)₹4.71");
    expect(rows.some((r) => r.startsWith("Taxable value"))).toBe(false);
    expect(rows).toContain("Grand total₹198.00");
  });

  it("keeps the add-on-top layout for normal bills", () => {
    mounted = mount(BillSummary, {
      invoice: { ...inclusiveInvoice, prices_include_tax: false },
      amountPaid: 0,
      amountDue: 198,
    });
    const rows = [...document.querySelectorAll("li")].map((li) => li.textContent || "");
    expect(rows).toContain("Sub total₹220.00");
    expect(rows).toContain("CGST (2.5%)+₹4.71");
    expect(rows.some((r) => r.startsWith("Taxable value"))).toBe(true);
  });
});

describe("ReceiptView with GST inside the prices", () => {
  const receipt = (extra: Partial<Receipt> = {}): Receipt => ({
    shop_name: "Demo",
    shop_code: "demo",
    currency_code: "INR",
    document_type: "tax_invoice",
    document_title: "TAX INVOICE",
    is_provisional: false,
    invoice_number: "2627-0010",
    status: "closed",
    is_duplicate: false,
    reprint_count: 0,
    closed_at: null,
    issued_at: null,
    issued_at_local: "18-10-2026 07:45 PM",
    timezone: "Asia/Kolkata",
    table_label: "",
    order_number: "ORD-0008",
    supplier: {
      legal_name: "Demo Foods",
      trade_name: "Demo Cafe",
      branch_name: "",
      gstin: "",
      fssai_license: "",
      address_lines: [],
      state_code: "32",
      state_name: "Kerala",
      phone: "",
      tax_regime: "regular",
    },
    buyer: null,
    place_of_supply: null,
    inter_state: false,
    reverse_charge: false,
    lines: [
      {
        name: "Chicken Biryani",
        hsn_sac_code: "996331",
        quantity: "1",
        unit_price: "220.00",
        amount: "220.00",
        taxable_value: "209.52",
        tax_rate: "5",
        line_total: "220.00",
      },
    ],
    subtotal: "220.00",
    prices_include_tax: true,
    discount_amount: "0.00",
    discount_reason: "",
    service_charge: { applied: false, label: "Service charge (voluntary)", type: "none", value: "0", amount: "0.00" },
    taxable_value: "209.52",
    tax_summary: [],
    cgst_total: "5.24",
    sgst_total: "5.24",
    igst_total: "0.00",
    tax_amount: "10.48",
    round_off: "0.00",
    total: "220.00",
    grand_total: "220.00",
    amount_in_words: "",
    amount_paid: "220.00",
    amount_due: "0.00",
    payments: [],
    fssai_line: "",
    legend: "Prices are inclusive of GST",
    footer: "Thank you",
    upi_qr: null,
    ...extra,
  });

  it("says the subtotal includes GST, shows GST as included and prints the legend", () => {
    mounted = mount(ReceiptView, { receipt: receipt(), paper: "80" });
    const text = document.body.textContent || "";
    expect(text).toContain("Sub total (incl. GST)₹220.00");
    expect(text).toContain("GST included₹10.48");
    expect(text).not.toContain("Total GST");
    expect(text).toContain("Prices are inclusive of GST");
    expect(text).toContain("BILL AMOUNT₹220.00");
  });

  it("older payloads without the flag keep the normal labels", () => {
    mounted = mount(ReceiptView, { receipt: receipt({ prices_include_tax: undefined, legend: "" }), paper: "58" });
    const text = document.body.textContent || "";
    expect(text).toContain("Total GST₹10.48");
    expect(text).not.toContain("incl. GST");
  });
});
