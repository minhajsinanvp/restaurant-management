// Bill looks (receipt.md § Bill looks, 2026-10-29): the browser bill prints Classic (default)
// or the Khamang style from the server's `bill_look`, plus `brand_line` as the last line.
// 2026-10-30: Item | Qty | Rate | Amount heads on both looks (58 mm: Item | Qty | Amount, no
// "2 x 40" row), BILL AMOUNT on both looks, and the optional `waiter_name` line.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { afterEach, describe, expect, it } from "vitest";

import { ReceiptView } from "@/components/pos/ReceiptView";
import {
  billLook,
  formatAmount,
  isWholeAmount,
  itemRowsWhole,
  KHAMANG_THANKS,
  receiptWaiter,
  type Receipt,
  type ReceiptLine,
} from "@/lib/receipt";

import { mount, type Mounted } from "./renderHelpers";

let mounted: Mounted | undefined;
afterEach(() => {
  mounted?.unmount();
  mounted = undefined;
});

const BRAND = "Billing software: MeelMate";

const gst5 = {
  rate: "5",
  taxable_value: "530.00",
  cgst_rate: "2.5",
  cgst_amount: "13.25",
  sgst_rate: "2.5",
  sgst_amount: "13.25",
  igst_rate: "5",
  igst_amount: "0.00",
  tax_amount: "26.50",
};

const line = (name: string, quantity: string, unit_price: string, amount: string, extra: Partial<ReceiptLine> = {}): ReceiptLine => ({
  name,
  hsn_sac_code: "996331",
  quantity,
  unit_price,
  amount,
  taxable_value: amount,
  tax_rate: "5",
  line_total: amount,
  ...extra,
});

/** The mockup's paid table bill (docs/v2/design/bill-print-design.html, section 1). */
const receipt = (extra: Partial<Receipt> = {}): Receipt => ({
  shop_name: "Demo Cafe",
  shop_code: "democafe",
  currency_code: "INR",
  document_type: "tax_invoice",
  layout: "compact",
  document_title: "BILL",
  bill_look: "classic",
  brand_line: BRAND,
  is_provisional: false,
  invoice_number: "2627-0081",
  status: "closed",
  is_duplicate: false,
  reprint_count: 0,
  closed_at: null,
  issued_at: null,
  issued_at_local: "29-10-2026 10:01 PM",
  timezone: "Asia/Kolkata",
  table_label: "T2",
  at_table: true,
  order_number: "ORD-0120",
  supplier: {
    legal_name: "Demo Cafe Foods LLP",
    trade_name: "Demo Cafe",
    branch_name: "",
    gstin: "32ABCDE1234F1Z9",
    fssai_license: "11223344556677",
    address_lines: ["12 Marine Drive", "Kochi - 682031"],
    state_code: "32",
    state_name: "Kerala",
    phone: "0484 2345678",
    tax_regime: "regular",
  },
  buyer: null,
  place_of_supply: null,
  inter_state: false,
  reverse_charge: false,
  lines: [
    line("Mandi Rice (Quarter)", "1", "180.00", "180.00"),
    line("Chicken Biryani (Full)", "1", "220.00", "220.00"),
    line("Lime Juice", "2", "40.00", "80.00"),
    line("Tender coconut (One)", "1", "50.00", "50.00"),
  ],
  subtotal: "530.00",
  prices_include_tax: false,
  discount_amount: "0.00",
  discount_reason: "",
  service_charge: { applied: false, label: "Service charge (voluntary)", type: "none", value: "0", amount: "0.00" },
  taxable_value: "530.00",
  tax_summary: [gst5],
  cgst_total: "13.25",
  sgst_total: "13.25",
  igst_total: "0.00",
  tax_amount: "26.50",
  round_off: "0.50",
  total: "557.00",
  grand_total: "557.00",
  amount_in_words: "",
  amount_paid: "557.00",
  amount_due: "0.00",
  payments: [{ method: "cash", amount: "557.00", reference: "" }],
  fssai_line: "FSSAI Lic. No. 11223344556677",
  legend: "",
  footer: "",
  upi_qr: null,
  ...extra,
});

const khamang = (extra: Partial<Receipt> = {}) => receipt({ bill_look: "khamang", ...extra });

function view(r: Receipt, paper: "58" | "80" = "80"): HTMLElement {
  mounted?.unmount();
  mounted = mount(ReceiptView, { receipt: r, paper });
  const article = document.querySelector<HTMLElement>("article.rcpt");
  if (!article) throw new Error("no receipt rendered");
  return article;
}

const text = (el: Element | null | undefined) => el?.textContent ?? "";
const rows = (selector: string) => [...document.querySelectorAll(selector)].map((el) => el.textContent);
const itemCells = () =>
  [...document.querySelectorAll(".rcpt-lines tbody tr:not(.rcpt-adj)")].map((tr) => [...tr.children].map((td) => td.textContent));
const LIME_58_DISCOUNT: Partial<ReceiptLine> = {
  discount: { type: "fixed", value: "10.00", reason: "", amount: "10.00" },
};
const metaPairs = () =>
  [...document.querySelectorAll(".rcpt-k-meta > div")].map((div) => [
    text(div.querySelector("dt")),
    text(div.querySelector("dd")),
  ]);

describe("bill look helpers", () => {
  it("prints Khamang only when the server says so", () => {
    expect(billLook({ bill_look: "khamang" })).toBe("khamang");
    expect(billLook({ bill_look: "classic" })).toBe("classic");
    expect(billLook({})).toBe("classic");
    expect(billLook({ bill_look: "fancy" })).toBe("classic");
    expect(billLook(null)).toBe("classic");
  });

  it("drops .00 only when every item row is whole", () => {
    expect(isWholeAmount("180.00")).toBe(true);
    expect(isWholeAmount("179.50")).toBe(false);
    expect(isWholeAmount("0.10")).toBe(false);
    expect(isWholeAmount("-40.00")).toBe(true);
    expect(itemRowsWhole([{ unit_price: "40.00", amount: "80.00" }])).toBe(true);
    expect(itemRowsWhole([{ unit_price: "40.00", amount: "80.00" }, { unit_price: "12.50", amount: "25.00" }])).toBe(false);
    expect(itemRowsWhole([])).toBe(false);
    expect(formatAmount("1234.00", 0)).toBe("1,234");
    expect(formatAmount("1234")).toBe("1,234.00");
  });

  it("prints a waiter only when the server sends a name", () => {
    expect(receiptWaiter({ waiter_name: " Anu " })).toBe("Anu");
    expect(receiptWaiter({ waiter_name: "" })).toBe("");
    expect(receiptWaiter({ waiter_name: "   " })).toBe("");
    expect(receiptWaiter({})).toBe("");
    expect(receiptWaiter({ waiter_name: 7 })).toBe("");
    expect(receiptWaiter(null)).toBe("");
  });
});

describe("Classic look", () => {
  it("is the default: compact bill, Bill No, big BILL AMOUNT, brand line last", () => {
    const article = view(receipt({ bill_look: undefined }));
    expect(article.classList.contains("rcpt-classic")).toBe(true);
    expect(text(document.querySelector(".rcpt-title"))).toBe("BILL");
    expect(text(article)).toContain("Bill No2627-0081");
    expect(text(article)).not.toContain("Invoice No");
    expect(text(document.querySelector(".rcpt-grand"))).toBe("BILL AMOUNT₹557.00");
    expect(text(article)).not.toMatch(/grand total/i);
    expect(rows(".rcpt-totals > div")).toContain("Round off+₹0.50");
    const last = article.lastElementChild;
    expect(last?.classList.contains("rcpt-brand")).toBe(true);
    expect(text(last)).toBe(BRAND);
  });

  it("80 mm: Item | Qty | Rate | Amount", () => {
    view(receipt());
    expect(rows(".rcpt-lines thead th")).toEqual(["Item", "Qty", "Rate", "Amount"]);
    expect(itemCells()[2]).toEqual(["Lime Juice", "2", "40.00", "80.00"]);
  });

  it("58 mm: Item | Qty | Rate | Amount too (2026-10-31), the quantity on the item's row", () => {
    const article = view(
      receipt({
        lines: [
          line("Mandi Rice (Q)", "1", "180.00", "180.00"),
          line("Lime Juice", "2", "40.00", "80.00", LIME_58_DISCOUNT),
        ],
      }),
      "58",
    );
    expect(article.classList.contains("rcpt-58")).toBe(true);
    expect(rows(".rcpt-lines thead th")).toEqual(["Item", "Qty", "Rate", "Amount"]);
    expect(itemCells()).toEqual([
      ["Mandi Rice (Q)", "1", "180.00", "180.00"],
      ["Lime Juice", "2", "40.00", "80.00"],
    ]);
    expect(text(article)).not.toContain("2 x 40");
    // The item adjustment spans Item + Qty + Rate, its amount under Amount.
    const adj = document.querySelector<HTMLTableCellElement>(".rcpt-adj td");
    expect(adj?.colSpan).toBe(3);
    expect(rows(".rcpt-adj")).toEqual(["Discount−10.00"]);
    // BILL AMOUNT label and amount each on their own line.
    expect(rows(".rcpt-grand > span")).toEqual(["BILL AMOUNT", "₹557.00"]);
  });

  it("waiter: 'Waiter: Anu' on its own line after the table / date rows", () => {
    view(receipt({ waiter_name: "Anu" }));
    const meta = [...document.querySelectorAll(".rcpt-meta > div")].map((d) => d.textContent);
    expect(meta).toEqual(["Bill No2627-0081", "Date29-10-2026 10:01 PM", "TableT2", "Waiter: Anu"]);
    expect(document.querySelector(".rcpt-meta > .rcpt-waiter")).not.toBeNull();
    // Takeaway pre-bill: after the order number.
    view(
      receipt({
        waiter_name: "Anu",
        is_provisional: true,
        status: "open",
        at_table: false,
        table_label: "",
        payments: [],
      }),
      "58",
    );
    const pre = [...document.querySelectorAll(".rcpt-meta > div")].map((d) => d.textContent);
    expect(pre).toEqual(["Date29-10-2026 10:01 PM", "OrderORD-0120", "Waiter: Anu"]);
  });

  it("no waiter line without a name (switch off, not a waiter, or an older API)", () => {
    for (const waiter_name of ["", "  ", undefined]) {
      const article = view(receipt({ waiter_name }));
      expect(document.querySelector(".rcpt-waiter")).toBeNull();
      expect(text(article)).not.toContain("Waiter");
    }
  });

  it("an unknown look prints Classic", () => {
    const article = view(receipt({ bill_look: "fancy" as Receipt["bill_look"] }));
    expect(article.classList.contains("rcpt-classic")).toBe(true);
    expect(document.querySelector(".rcpt-k-meta")).toBeNull();
  });

  it("no brand line when the shop switched it off (or an older API)", () => {
    view(receipt({ brand_line: "" }));
    expect(document.querySelector(".rcpt-brand")).toBeNull();
    view(receipt({ brand_line: undefined }), "58");
    expect(document.querySelector(".rcpt-brand")).toBeNull();
  });

  it("brand line comes after the shop's footer", () => {
    const article = view(receipt({ footer: "Visit again" }));
    expect(article.lastElementChild?.previousElementSibling?.classList.contains("rcpt-foot")).toBe(true);
    expect(text(article).endsWith(`Visit again${BRAND}`)).toBe(true);
  });
});

describe("Khamang style", () => {
  it("paid table bill: the mockup's layout and values", () => {
    const article = view(khamang());
    expect(article.classList.contains("rcpt-khamang")).toBe(true);
    expect(text(document.querySelector(".rcpt-k-head h1"))).toBe("DEMO CAFE");
    for (const kept of ["Demo Cafe Foods LLP", "12 Marine Drive", "Ph: 0484 2345678", "FSSAI: 11223344556677"]) {
      expect(text(document.querySelector(".rcpt-k-head"))).toContain(kept);
    }
    expect(text(document.querySelector(".rcpt-k-head .rcpt-strong"))).toBe("GSTIN: 32ABCDE1234F1Z9");
    expect(text(document.querySelector(".rcpt-k-title"))).toBe("BILL");
    expect(metaPairs()).toEqual([
      ["BILL NO", "2627-0081"],
      ["TABLE", "T2"],
      ["DATE", "29-10-2026 10:01 PM"],
    ]);
    // BILL NO and TABLE share a row, DATE gets its own.
    expect(document.querySelector(".rcpt-k-no + .rcpt-k-table")).not.toBeNull();
    expect(document.querySelector(".rcpt-k-table + .rcpt-k-wide")?.textContent).toBe("DATE29-10-2026 10:01 PM");

    expect(rows(".rcpt-k-lines thead th")).toEqual(["Item", "Qty", "Rate", "Amount"]);
    const items = [...document.querySelectorAll(".rcpt-k-lines tbody tr")].map((tr) =>
      [...tr.children].map((td) => td.textContent),
    );
    expect(items).toEqual([
      ["MANDI RICE (QUARTER)", "1", "180", "180"],
      ["CHICKEN BIRYANI (FULL)", "1", "220", "220"],
      ["LIME JUICE", "2", "40", "80"],
      ["TENDER COCONUT (ONE)", "1", "50", "50"],
    ]);

    expect(rows(".rcpt-k-totals > div")).toEqual([
      "Taxable value530.00",
      "CGST 2.5%13.25",
      "SGST 2.5%13.25",
      "Round off+0.50",
    ]);
    expect(text(document.querySelector(".rcpt-k-amount"))).toBe("BILL AMOUNT557.00");
    expect(rows(".rcpt-k-pays > div")).toEqual(["Paid by CASH557.00"]);
    expect(text(document.querySelector(".rcpt-k-foot"))).toBe(KHAMANG_THANKS);
    expect(text(article.lastElementChild)).toBe(BRAND);
    // No currency sign, no E & O.E, no Invoice No, no Grand total, no waiter unless sent.
    for (const gone of ["₹", "E & O.E", "Invoice No", "Grand total", "Sub total", "SAC", "Particulars", "WAITER"]) {
      expect(text(article)).not.toContain(gone);
    }
  });

  it("waiter: WAITER row under BILL NO / TABLE, before DATE", () => {
    view(khamang({ waiter_name: " Anu " }));
    expect(metaPairs()).toEqual([
      ["BILL NO", "2627-0081"],
      ["TABLE", "T2"],
      ["WAITER", "Anu"],
      ["DATE", "29-10-2026 10:01 PM"],
    ]);
    // Same style as the other detail rows: label normal (dt), value bold (dd), its own row.
    expect(document.querySelector(".rcpt-k-table + .rcpt-k-waiter.rcpt-k-wide + .rcpt-k-wide")?.textContent).toBe(
      "DATE29-10-2026 10:01 PM",
    );
    view(khamang({ waiter_name: "" }));
    expect(document.querySelector(".rcpt-k-waiter")).toBeNull();
  });

  it("one item row with paise keeps paise on every row", () => {
    view(
      khamang({
        lines: [line("Tea", "2", "12.50", "25.00"), line("Puffs", "1", "30.00", "30.00")],
      }),
    );
    const items = [...document.querySelectorAll(".rcpt-k-lines tbody tr")].map((tr) =>
      [...tr.children].map((td) => td.textContent),
    );
    expect(items).toEqual([
      ["TEA", "2", "12.50", "25.00"],
      ["PUFFS", "1", "30.00", "30.00"],
    ]);
  });

  it("open takeaway bill: TOKEN under BILL and ORDER NO, never a bill number", () => {
    const article = view(
      khamang({
        is_provisional: true,
        status: "open",
        invoice_number: "OPEN-7f3a",
        order_number: "ORD-0123",
        table_label: "",
        at_table: false,
        token_number: 23,
        token_label: "Token 23",
        payments: [],
        amount_paid: "0.00",
        amount_due: "557.00",
      }),
    );
    const heading = document.querySelector(".rcpt-k-heading");
    expect(text(heading?.querySelector(".rcpt-k-title"))).toBe("BILL");
    expect(text(heading?.querySelector(".rcpt-k-title + .rcpt-k-token"))).toBe("TOKEN 23");
    expect(metaPairs()).toEqual([
      ["ORDER NO", "ORD-0123"],
      ["DATE", "29-10-2026 10:01 PM"],
    ]);
    expect(text(article)).not.toContain("OPEN-");
    expect(text(article)).not.toContain("BILL NO");
    expect(document.querySelector(".rcpt-k-pays")).toBeNull(); // nothing paid, no balance row
    expect(document.querySelector(".rcpt-upi")).toBeNull();
  });

  it("open table bill: ORDER NO with the table", () => {
    view(khamang({ is_provisional: true, status: "open", order_number: "ORD-0124", payments: [] }));
    expect(metaPairs().slice(0, 2)).toEqual([
      ["ORDER NO", "ORD-0124"],
      ["TABLE", "T2"],
    ]);
  });

  it("keeps every value Classic prints", () => {
    const article = view(
      khamang({
        is_duplicate: true,
        is_no_charge: false,
        inter_state: true,
        place_of_supply: { state_code: "29", state_name: "Karnataka" },
        buyer: { name: "Acme Pvt Ltd", gstin: "29AAAAA0000A1Z5", address: "Bengaluru", phone: "9000000001" },
        lines: [
          line("Biryani", "2", "220.00", "440.00", {
            modifiers: [{ name: "Extra raita", price: "20.00" }],
            discount: { type: "percent", value: "10", reason: "Regular", amount: "44.00" },
          }),
          line("Water", "1", "20.00", "20.00", { tax_rate: "18", packing_amount: "10.00" }),
        ],
        subtotal: "460.00",
        line_discount_amount: "44.00",
        discount_amount: "16.00",
        discount_reason: "Festival",
        service_charge: { applied: true, label: "Service charge (voluntary)", type: "percent", value: "5", amount: "20.00" },
        packing_charge_amount: "10.00",
        taxable_value: "430.00",
        tax_summary: [
          { ...gst5, taxable_value: "410.00", igst_rate: "5", igst_amount: "20.50", cgst_amount: "0.00", sgst_amount: "0.00" },
          { ...gst5, rate: "18", taxable_value: "20.00", igst_rate: "18", igst_amount: "3.60", cgst_amount: "0.00", sgst_amount: "0.00" },
        ],
        igst_total: "24.10",
        cgst_total: "0.00",
        sgst_total: "0.00",
        round_off: "-0.10",
        grand_total: "454.00",
        payments: [
          { method: "upi", amount: "400.00", reference: "UTR123" },
        ],
        amount_paid: "400.00",
        amount_due: "54.00",
        legend: "Composition taxable person, not eligible to collect tax on supplies",
        footer: "Thank you, come again",
      }),
    );
    const all = text(article);
    // Banner above the shop name.
    expect(article.firstElementChild?.textContent).toBe("DUPLICATE");
    expect(metaPairs()).toContainEqual(["PLACE OF SUPPLY", "Karnataka (29)"]);
    for (const kept of ["Billed to", "Acme Pvt Ltd", "GSTIN: 29AAAAA0000A1Z5", "SAC 996331"]) {
      expect(all).toContain(kept);
    }
    expect(rows(".rcpt-mod")).toEqual(["+ Extra raita 20"]);
    expect(rows(".rcpt-k-lines .rcpt-sub")).toEqual(["SAC 996331 · GST 5%", "SAC 996331 · GST 18%"]);
    expect(rows(".rcpt-adj")).toEqual(["Discount 10% (Regular)−44.00"]);
    expect(rows(".rcpt-k-totals > div")).toEqual([
      "Sub total460.00",
      "Item discounts−44.00",
      "Discount (Festival)−16.00",
      "Service charge (voluntary) @ 5%20.00",
      "Packing charge10.00",
      "Taxable value430.00",
      "IGST 5% on 410.0020.50",
      "IGST 18% on 20.003.60",
      "Round off−0.10",
    ]);
    expect(text(document.querySelector(".rcpt-k-amount"))).toBe("BILL AMOUNT454.00");
    expect(rows(".rcpt-k-pays > div")).toEqual(["Paid by UPI · UTR123400.00", "Balance due54.00"]);
    expect(text(document.querySelector(".rcpt-k-note"))).toContain("Composition taxable person");
    // The shop's own message replaces the default thank-you.
    expect(text(document.querySelector(".rcpt-k-foot"))).toBe("Thank you, come again");
    expect(all).not.toContain(KHAMANG_THANKS);
  });

  it("void and complimentary banners sit above the shop name", () => {
    const article = view(khamang({ status: "void", is_no_charge: true }));
    const order = [...article.children].slice(0, 3).map((el) => el.className);
    expect(order).toEqual(["rcpt-duplicate", "rcpt-nc", "rcpt-head rcpt-k-head"]);
  });

  it("prints the UPI block only when the server sends one", () => {
    view(
      khamang({
        is_provisional: true,
        status: "open",
        payments: [],
        amount_due: "557.00",
        upi_qr: { uri: "upi://pay?pa=demo@okaxis&am=557.00", vpa: "demo@okaxis", payee_name: "Demo Cafe", amount: "557.00" },
      }),
    );
    expect(text(document.querySelector(".rcpt-upi"))).toContain("Scan to pay 557.00");
    expect(text(document.querySelector(".rcpt-upi"))).toContain("UPI: demo@okaxis");
  });

  it("58 mm: Item | Qty | Rate | Amount too (2026-10-31), no 2 x 40 row", () => {
    const article = view(khamang(), "58");
    expect(article.classList.contains("rcpt-58")).toBe(true);
    expect(rows(".rcpt-k-lines thead th")).toEqual(["Item", "Qty", "Rate", "Amount"]);
    expect(itemCells()).toEqual([
      ["MANDI RICE (QUARTER)", "1", "180", "180"],
      ["CHICKEN BIRYANI (FULL)", "1", "220", "220"],
      ["LIME JUICE", "2", "40", "80"],
      ["TENDER COCONUT (ONE)", "1", "50", "50"],
    ]);
    expect(text(article)).not.toContain("2 x 40");
    expect(text(document.querySelector(".rcpt-k-amount"))).toBe("BILL AMOUNT557.00");
    expect(rows(".rcpt-k-amount > span")).toEqual(["BILL AMOUNT", "557.00"]);
    // An item adjustment spans Item + Qty + Rate.
    view(khamang({ lines: [line("Lime Juice", "2", "40.00", "80.00", LIME_58_DISCOUNT)] }), "58");
    expect(document.querySelector<HTMLTableCellElement>(".rcpt-adj td")?.colSpan).toBe(3);
    expect(rows(".rcpt-adj")).toEqual(["Discount−10.00"]);
  });

  it("no brand line when switched off", () => {
    const article = view(khamang({ brand_line: "" }));
    expect(document.querySelector(".rcpt-brand")).toBeNull();
    expect(article.lastElementChild?.classList.contains("rcpt-k-foot")).toBe(true);
  });
});

describe("receipt.css", () => {
  const css = readFileSync(resolve(__dirname, "../../src/styles/receipt.css"), "utf8");

  it("leaves about 2 cm of paper under the last line on both widths", () => {
    expect(css).toMatch(/\.rcpt\s*\{[^}]*padding:\s*4mm 3mm 10mm;/);
    expect(css).toMatch(/\.rcpt-58\s*\{[^}]*padding:\s*3mm 2mm 10mm;/);
  });

  it("58 mm BILL AMOUNT: label double size like the amount (no smaller label), amount right-aligned", () => {
    expect(css).toMatch(/\.rcpt \.rcpt-grand\s*\{[^}]*font-size:\s*1\.8em;/);
    const narrow = css.match(/\.rcpt-58 \.rcpt-grand\s*\{([^}]*)\}/)?.[1] ?? "";
    expect(narrow).toContain("display: block");
    expect(narrow).not.toContain("font-size");
    const amount = css.match(/\.rcpt-58 \.rcpt-grand > span:last-child\s*\{([^}]*)\}/)?.[1] ?? "";
    expect(amount).toContain("text-align: right");
    expect(amount).not.toContain("font-size");
    expect(css).not.toContain("rcpt-k-qty");
  });
});
