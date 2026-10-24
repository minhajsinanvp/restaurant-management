// Compact bill (receipt.md § Compact bill): every bill gets `layout: "compact"` and the browser
// receipt keeps only the lines the law needs. Amounts are server values only.
import { afterEach, describe, expect, it } from "vitest";

import { ReceiptView } from "@/components/pos/ReceiptView";
import type { Receipt } from "@/lib/receipt";

import { mount, type Mounted } from "./renderHelpers";

let mounted: Mounted | undefined;
afterEach(() => {
  mounted?.unmount();
  mounted = undefined;
});

const gst5 = {
  rate: "5",
  taxable_value: "747.62",
  cgst_rate: "2.5",
  cgst_amount: "18.69",
  sgst_rate: "2.5",
  sgst_amount: "18.69",
  igst_rate: "5",
  igst_amount: "0.00",
  tax_amount: "37.38",
};

const line = (name: string, quantity: string, unit_price: string, amount: string) => ({
  name,
  hsn_sac_code: "996331",
  quantity,
  unit_price,
  amount,
  taxable_value: amount,
  tax_rate: "5",
  line_total: amount,
});

const receipt = (extra: Partial<Receipt> = {}): Receipt => ({
  shop_name: "Demo Arabic Restaurant",
  shop_code: "demo",
  currency_code: "INR",
  document_type: "tax_invoice",
  layout: "compact",
  document_title: "TAX INVOICE",
  is_provisional: false,
  invoice_number: "2627-0001",
  status: "closed",
  is_duplicate: false,
  reprint_count: 0,
  closed_at: null,
  issued_at: null,
  issued_at_local: "24-10-2026 10:22 PM",
  timezone: "Asia/Kolkata",
  table_label: "Counter",
  at_table: false,
  order_number: "ORD-0001",
  supplier: {
    legal_name: "Demo Arabic Restaurant",
    trade_name: "Demo Arabic Restaurant",
    branch_name: "",
    gstin: "32ABCDE1234F1Z9",
    fssai_license: "11322999000123",
    address_lines: ["MG Road, Kochi"],
    state_code: "32",
    state_name: "Kerala",
    phone: "9000000000",
    tax_regime: "regular",
  },
  buyer: null,
  place_of_supply: null,
  inter_state: false,
  reverse_charge: false,
  lines: [
    line("Chicken mandhi (Quarter)", "3", "160.00", "480.00"),
    line("Alfaham (Half)", "1", "270.00", "270.00"),
    line("Mint lime", "1", "35.00", "35.00"),
  ],
  subtotal: "785.00",
  prices_include_tax: true,
  discount_amount: "0.00",
  discount_reason: "",
  service_charge: { applied: false, label: "Service charge (voluntary)", type: "none", value: "0", amount: "0.00" },
  taxable_value: "747.62",
  tax_summary: [gst5],
  cgst_total: "18.69",
  sgst_total: "18.69",
  igst_total: "0.00",
  tax_amount: "37.38",
  round_off: "0.00",
  total: "785.00",
  grand_total: "785.00",
  amount_in_words: "",
  amount_paid: "785.00",
  amount_due: "0.00",
  payments: [{ method: "cash", amount: "785.00", reference: "" }],
  fssai_line: "FSSAI Lic. No. 11322999000123",
  legend: "",
  footer: "",
  upi_qr: null,
  ...extra,
});

const view = (r: Receipt) => {
  mounted = mount(ReceiptView, { receipt: r, paper: "58" });
  return document.body.textContent || "";
};

describe("ReceiptView compact layout", () => {
  it("keeps the legal lines and drops the rest", () => {
    const text = view(receipt());
    for (const kept of [
      "GSTIN: 32ABCDE1234F1Z9",
      "FSSAI: 11322999000123",
      "Bill No2627-0001",
      "Taxable value₹747.62",
      "CGST 2.5%₹18.69",
      "SGST 2.5%₹18.69",
      "Grand total₹785.00",
      "Paid · CASH₹785.00",
    ]) {
      expect(text).toContain(kept);
    }
    for (const gone of [
      "State:",
      "Table",
      "Order",
      "SAC",
      "GST 5%",
      "Sub total",
      "GST included",
      "reverse charge",
      "FSSAI Lic.",
    ]) {
      expect(text).not.toContain(gone);
    }
    expect(document.querySelector(".rcpt-tax")).toBeNull();
    expect(document.querySelector(".rcpt-foot")).toBeNull(); // no message, no legend
  });

  it("pre-bill: order number instead of a draft bill number", () => {
    const text = view(receipt({ is_provisional: true, status: "open", document_title: "PRE-BILL (NOT A TAX INVOICE)", payments: [] }));
    expect(text).toContain("OrderORD-0001");
    expect(text).not.toContain("Draft");
    expect(text).not.toContain("Payment pending");
  });

  it("table bill: the table, never the order number", () => {
    const pre = view(receipt({ table_label: "T4", at_table: true, is_provisional: true, status: "open", payments: [] }));
    expect(pre).toContain("TableT4");
    expect(pre).not.toContain("ORD-0001");
    mounted?.unmount();
    const paid = view(receipt({ table_label: "T4", at_table: true }));
    expect(paid).toContain("TableT4");
    expect(paid).toContain("Bill No2627-0001");
  });

  it("shows Sub total only with an adjustment, rates with their taxable value", () => {
    const text = view(
      receipt({
        discount_amount: "20.00",
        tax_summary: [gst5, { ...gst5, rate: "18", taxable_value: "21.18", cgst_rate: "9", cgst_amount: "1.91", sgst_rate: "9", sgst_amount: "1.91" }],
      }),
    );
    expect(text).toContain("Sub total (incl. GST)₹785.00");
    expect(text).toContain("CGST 2.5% on 747.62₹18.69");
    expect(text).toContain("SGST 9% on 21.18₹1.91");
  });

  it("prints the shop's own message and the composition legend", () => {
    const text = view(receipt({ footer: "Visit again", legend: "Composition taxable person" }));
    expect(text).toContain("Visit again");
    expect(text).toContain("Composition taxable person");
  });

  it("full layout is unchanged without the key", () => {
    const text = view(receipt({ layout: undefined, footer: "Thank you" }));
    expect(text).toContain("State: Kerala (32)");
    expect(text).toContain("TableCounter");
    expect(text).toContain("SAC 996331");
    expect(text).toContain("Tax payable on reverse charge: No");
    expect(text).toContain("FSSAI Lic. No. 11322999000123");
    expect(document.querySelector(".rcpt-tax")).not.toBeNull();
  });
});
