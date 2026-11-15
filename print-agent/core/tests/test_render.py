"""Renderer tests — run from print-agent/macos:

    python -m unittest discover -s tests -v

Fixtures in tests/fixtures/ are real payloads from the democafe dev shop
(billing.receipt.build_receipt, fiscal credit note, cashdesk Z snapshot, KOT enqueue,
table move slips from orders.table_moves, item discounts / complimentary bills and the
Z report with their totals, a KOT with long kitchen notes, a parcel bill with packing
charges and its Z report, a takeaway KOT / bill / move slip with a token — generated in a
rolled-back transaction).
"""
from __future__ import annotations

import copy
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from meelmate_print import preview as preview_mod  # noqa: E402
from meelmate_print.render import (  # noqa: E402
    COLS_58,
    COLS_80,
    Doc,
    build_job,
    build_kot,
    build_kot_move,
    escpos_drawer,
    escpos_qr,
    paper_cols,
    render_job,
    resolve_kot_layout,
    to_text,
)

FIX = Path(__file__).resolve().parent / "fixtures"
QR_STORE = b"\x1d\x28\x6b"


def job(name: str) -> dict:
    return json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))


def text(j: dict, cols: int = COLS_58) -> str:
    return to_text(build_job(j, cols=cols))


def assert_fits(tc: unittest.TestCase, doc: Doc) -> None:
    for op in doc.ops:
        if op[0] in ("text", "segs"):
            line = op[1] if op[0] == "text" else "".join(v for v, _ in op[1])
            size = op[4] if op[0] == "text" else op[3]
            limit = doc.cols // 2 if size == "big" else doc.cols
            tc.assertLessEqual(len(line), limit, f"too wide for {doc.cols}: {line!r}")
            line.encode("ascii")  # printable ASCII only


def total_amount(lines: list[str], label: str = "BILL AMOUNT") -> str:
    """The double-size total (agent 1.2.0; labelled BILL AMOUNT in both looks since 1.2.3):
    'BILL AMOUNT 785.00' on one row when it fits half the columns (80 mm), else the label and
    then the amount on the next row (58 mm). Returns the amount without the doubling spaces of
    ``to_text``."""
    key = label.replace(" ", "")
    for i, ln in enumerate(lines):
        flat = ln.replace(" ", "")
        if flat.startswith(key):
            return flat[len(key):] or lines[i + 1].replace(" ", "")
    raise AssertionError(f"no {label} in {lines!r}")


ALL = [
    "bill_gst", "bill_igst", "bill_composition", "bill_duplicate", "bill_prebill",
    "credit_note", "z_report", "kot_new", "kot_addon", "kot_cancel", "kot_bar",
    "kot_modifiers", "bill_modifiers", "kot_move", "kot_move_bar",
    "bill_line_discounts", "bill_no_charge", "z_report_discounts", "kot_notes",
    "bill_packing", "z_report_packing", "kot_token", "bill_token", "kot_move_token",
    "bill_compact_prebill", "bill_compact", "bill_compact_table_prebill", "bill_compact_table",
    "expense_voucher", "expense_voucher_salary", "expense_voucher_cancelled", "sales_statement",
]
DRAWER = ["drawer_cash", "drawer_no_sale"]


class WidthAndBytesTests(unittest.TestCase):
    def test_every_fixture_fits_58_and_80(self):
        for name in ALL:
            for cols in (COLS_58, COLS_80):
                with self.subTest(name=name, cols=cols):
                    doc = build_job(job(name), cols=cols)
                    assert_fits(self, doc)
                    for line in to_text(doc).splitlines():
                        self.assertLessEqual(len(line), cols, line)

    def test_escpos_frame(self):
        for name in ALL:
            with self.subTest(name=name):
                data = render_job(job(name), cols=COLS_58)
                self.assertTrue(data.startswith(b"\x1b\x40"))
                self.assertTrue(data.endswith(b"\x1d\x56\x00"))

    def test_paper_cols(self):
        self.assertEqual(paper_cols(58), 32)
        self.assertEqual(paper_cols("80mm"), 48)
        self.assertEqual(paper_cols("80", cols=42), 42)
        self.assertEqual(paper_cols(None), 32)


class BillTests(unittest.TestCase):
    def test_regular_gst_bill(self):
        t = text(job("bill_gst"))
        lines = t.splitlines()
        for needle in (
            "Demo Cafe Foods LLP", "GSTIN: 32ABCDE1234F1Z9", "State: Kerala, Code: 32",
            "TAX INVOICE", "Invoice No:", "2627-0045", "Place of supply: Kerala (32)",
            "Bill to:", "GSTIN: 32AAACA1234A1Z5", "SAC 996331 (all items)",
            "Discount (Regular guest)", "Service charge (voluntary)", "Taxable value",
            "Total GST", "Round off", "B I L L   A M O U N T", "Rupees Nine Hundred Thirteen",
            "Paid - CASH", "Reverse charge: No", "FSSAI Lic. No. 11223344556677",
        ):
            self.assertIn(needle, t)
        self.assertTrue(any(l.startswith("CGST   2.5%") and l.endswith("21.74") for l in lines))
        self.assertTrue(any(l.startswith("SGST   2.5%") for l in lines))
        self.assertNotIn("IGST", t)
        self.assertEqual(total_amount(lines), "913.00")
        self.assertIn("Item          Qty    Rate Amount", lines)  # 1.2.5: 58 mm has Rate too
        self.assertIn("Ada pradhaman   2   80.00 160.00", lines)  # qty on the item's row
        self.assertNotIn("DUPLICATE", t)

    def test_grand_total_is_double_size_bold(self):
        # 1.2.0 (receipt.md § Bill looks): double width + height; double height alone looked
        # squeezed. 80 mm: one row of 24 double-size letters. 1.2.3: BILL AMOUNT, not GRAND TOTAL.
        doc = build_job(job("bill_gst"), cols=COLS_80)
        ops = [op for op in doc.ops if op[0] == "text" and op[1].startswith("BILL AMOUNT")]
        self.assertEqual(ops[0][1], "BILL AMOUNT       913.00")
        self.assertEqual(ops[0][3:], (True, "big"))
        data = render_job(job("bill_gst"), cols=COLS_80).replace(b"\x1b\x45\x01", b"")
        self.assertIn(b"\x1d\x21\x11BILL AMOUNT", data)
        self.assertNotIn(b"GRAND TOTAL", data)
        # 58 mm: 'BILL AMOUNT 913.00' is more than 16 double-size letters → the label (double
        # size too since 1.2.3), then the amount double size, right-aligned, on the next row.
        doc = build_job(job("bill_gst"))
        i = next(n for n, op in enumerate(doc.ops) if op[0] == "text" and op[1] == "BILL AMOUNT")
        self.assertEqual(doc.ops[i][3:], (True, "big"))
        self.assertEqual(doc.ops[i + 1][1], "          913.00")
        self.assertEqual(doc.ops[i + 1][3:], (True, "big"))

    def test_80mm_columns(self):
        lines = text(job("bill_gst"), COLS_80).splitlines()
        self.assertIn("Item                    Qty      Rate     Amount", lines)
        self.assertTrue(any(l.startswith("Beef fry") and l.endswith("3    240.00     720.00") for l in lines))

    def test_igst_bill(self):
        t = text(job("bill_igst"))
        self.assertIn("Place of supply: Karnataka (29)", t)
        self.assertTrue(any(l.startswith("IGST     5%") for l in t.splitlines()))
        self.assertNotIn("CGST", t)
        self.assertNotIn("SGST", t)

    def test_composition_bill_of_supply(self):
        t = text(job("bill_composition"))
        self.assertIn("BILL OF SUPPLY", t)
        self.assertIn("Bill No:", t)
        self.assertIn("Composition taxable person", t)
        self.assertNotIn("GST ", t.replace("GSTIN", ""))
        self.assertNotIn("Taxable value", t)

    def test_duplicate_banner(self):
        t = text(job("bill_duplicate"))
        self.assertEqual(t.splitlines()[0].strip(), "** DUPLICATE **")
        self.assertIn(b"DUPLICATE", render_job(job("bill_duplicate")))

    def test_void_banner(self):
        j = job("bill_gst")
        j["payload"]["status"] = "void"
        self.assertEqual(text(j).splitlines()[0].strip(), "*** VOID ***")

    def test_prebill_never_prints_provisional_number(self):
        j = job("bill_prebill")
        self.assertTrue(j["payload"]["invoice_number"].startswith("OPEN-"))
        t = text(j)
        self.assertIn("PRE-BILL (NOT A TAX INVOICE)", t)
        self.assertNotIn("OPEN-", t)
        self.assertNotIn("Invoice No", t)
        self.assertIn("Balance due", t)
        # Even if is_provisional is missing, an OPEN- ref is not an invoice number.
        j["payload"].pop("is_provisional")
        self.assertNotIn("OPEN-", text(j))

    def test_upi_qr_native_command(self):
        j = job("bill_prebill")
        uri = j["payload"]["upi_qr"]["uri"].encode()
        data = render_job(j)
        self.assertIn(b"\x1d\x28\x6b\x04\x00\x31\x41\x32\x00", data)  # model 2
        self.assertIn(b"\x31\x50\x30" + uri, data)  # store
        self.assertIn(b"\x1d\x28\x6b\x03\x00\x31\x51\x30", data)  # print
        n = len(uri) + 3
        self.assertIn(QR_STORE + bytes([n & 0xFF, n >> 8]) + b"\x31\x50\x30", data)
        self.assertIn(b"UPI ID: democafe@okaxis", data)  # text fallback
        no_qr = render_job(j, qr=False)
        self.assertNotIn(QR_STORE, no_qr)
        self.assertIn(b"UPI ID: democafe@okaxis", no_qr)

    def test_closed_bill_has_no_qr(self):
        self.assertNotIn(QR_STORE, render_job(job("bill_gst")))

    def test_escpos_qr_length_bytes(self):
        data = escpos_qr("x" * 300, module=6)
        self.assertIn(QR_STORE + bytes([303 & 0xFF, 303 >> 8]) + b"\x31\x50\x30", data)
        self.assertIn(b"\x31\x43\x06", data)

    def test_mixed_sac_and_rates_print_per_line(self):
        j = job("bill_gst")
        j["payload"]["lines"][1]["hsn_sac_code"] = "210690"
        j["payload"]["lines"][1]["tax_rate"] = "18"
        t = text(j)
        self.assertNotIn("(all items)", t)
        self.assertIn("SAC 210690", t)
        self.assertIn("GST 18%", t)

    def test_long_names_wrap(self):
        j = job("bill_gst")
        j["payload"]["lines"][0]["name"] = "Special Kerala Sadya with Payasam and Extra Papadam"
        for cols in (COLS_58, COLS_80):
            doc = build_job(j, cols=cols)
            assert_fits(self, doc)
            self.assertIn("Papadam", to_text(doc))

    def test_unicode_is_safe(self):
        j = job("bill_gst")
        j["payload"]["lines"][0]["name"] = "പായസം Payasam"
        j["payload"]["footer"] = "Thank you — visit again ₹"
        t = text(j)
        self.assertIn("Thank you - visit again Rs.", t)
        self.assertIn("? Payasam", t)
        render_job(j)  # no encoding error

    def test_legacy_payload_still_prints(self):
        legacy = {
            "kind": "bill",
            "payload": {
                "shop_name": "Old Cafe", "shop_code": "oldcafe", "invoice_number": "INV-0001",
                "table_label": "T1", "order_number": "12", "closed_at": "2026-09-01T10:00:00+00:00",
                "lines": [{"name": "Tea", "quantity": "2.000", "line_total": "42.00"}],
                "subtotal": "40.00", "discount_amount": "0.00", "service_charge_amount": "0.00",
                "tax_split_halves": True, "cgst_rate_percent": "2.50", "sgst_rate_percent": "2.50",
                "cgst_amount": "1.00", "sgst_amount": "1.00", "tax_amount": "2.00",
                "total": "42.00", "payments": [{"method": "cash", "amount": "42.00"}],
                "footer": "Thanks",
            },
        }
        t = text(legacy)
        for needle in ("Old Cafe", "oldcafe", "Bill:", "INV-0001", "Table: T1", "Order #12",
                       "CGST 2.5%", "SGST 2.5%", "B I L L   A M O U N T", "42.00", "Thanks"):
            self.assertIn(needle, t)
        # no unit_price on so old a payload: the Rate column stays blank
        self.assertTrue(any(l.startswith("Tea ") and l.endswith("   2        42.00") for l in t.splitlines()))
        self.assertNotIn("Reverse charge", t)  # key absent -> not printed
        assert_fits(self, build_job(legacy))


class CompactBillTests(unittest.TestCase):
    """Agent 0.9.0: ``layout: "compact"`` (receipt.md § Compact bill, every bill).
    Fixtures: a quick-bill pre-bill and its paid tax invoice, and the same items as a table T4
    pre-bill and its paid (UPI) tax invoice (prices include 5 % GST)."""

    def test_table_prebill_58mm(self):
        lines = text(job("bill_compact_table_prebill")).splitlines()
        self.assertEqual(lines[5:9], [
            "-" * 32,
            "  PRE-BILL (NOT A TAX INVOICE)",
            "Table: T4    24-10-2026 11:40 PM",
            "-" * 32,
        ])
        self.assertEqual(total_amount(lines), "785.00")
        self.assertNotIn("TOKEN", "".join(lines).replace(" ", ""))
        self.assertNotIn("ORD-", "\n".join(lines))

    def test_table_paid_bill_puts_the_table_on_the_date_row(self):
        t = text(job("bill_compact_table"))
        self.assertIn("Invoice No:            2627-0001\nTable: T4    24-10-2026 11:40 PM\n", t)
        self.assertNotIn("Date:", t)
        self.assertIn("Paid - UPI                785.00\n  Ref: UPI-4418", t)

    def test_long_table_label_wraps(self):
        j = job("bill_compact_table")
        j["payload"]["table_label"] = "Garden terrace family table 12"
        for cols in (COLS_58, COLS_80):
            doc = build_job(j, cols=cols)
            assert_fits(self, doc)
            self.assertIn("Date:", to_text(doc))
        self.assertIn("Table: Garden terrace family\ntable 12\nDate:", text(j))
        self.assertIn("Table: Garden terrace family table 12\nDate:", text(j, cols=COLS_80))

    def test_takeaway_ticket_has_no_table_row(self):
        j = job("bill_compact_prebill")
        self.assertIs(j["payload"]["at_table"], False)
        self.assertNotIn("Table:", text(j))

    def test_prebill_58mm_is_exactly_the_agreed_slip(self):
        lines = text(job("bill_compact_prebill")).splitlines()
        total = "B I L L   A M O U N T"
        self.assertEqual(lines[: lines.index(total) + 2], [
            "     Demo Arabic Restaurant",
            "         MG Road, Kochi",
            "         Ph: 9000000000",
            "     GSTIN: 32ABCDE1234F1Z9",
            "     FSSAI: 11322999000123",
            "-" * 32,
            "  PRE-BILL (NOT A TAX INVOICE)",
            "         T O K E N   1",
            "24-10-2026 10:22 PM     ORD-0001",
            "-" * 32,
            "Item          Qty    Rate Amount",  # 1.2.5: Rate on 58 mm too, names wrap
            "Chicken         3  160.00 480.00",
            "  mandhi (Quarter)",  # the rest of a long name uses the paper's width
            "Alfaham         1  270.00 270.00",
            "  (Half)",
            "Mint lime       1   35.00  35.00",
            "-" * 32,
            "Taxable value             747.62",
            "CGST 2.5%                  18.69",
            "SGST 2.5%                  18.69",
            total,  # 1.2.3: the label double size too
            "                    7 8 5 . 0 0",  # 1.2.0: double size under the label (58 mm)
        ])
        self.assertNotIn("-" * 32, lines[lines.index(total):])

    def test_paid_bill_keeps_only_the_legal_lines(self):
        t = text(job("bill_compact"))
        for kept in ("TAX INVOICE", "Invoice No:            2627-0001",
                     "Date:        24-10-2026 10:22 PM", "GSTIN: 32ABCDE1234F1Z9",
                     "FSSAI: 11322999000123", "CGST 2.5%", "Paid - CASH               785.00"):
            self.assertIn(kept, t)
        self.assertIn("Item          Qty    Rate Amount", t)  # 1.2.3: every bill has it
        for gone in ("State:", "Table:", "Order #", "Place of supply", "SAC ",
                     "Subtotal", "Total GST", "Rupees", "Balance due", "Reverse charge",
                     "FSSAI Lic.", "Prices are inclusive", "Thank you"):
            self.assertNotIn(gone, t)

    def test_80mm_keeps_the_column_heading(self):
        t = text(job("bill_compact"), cols=COLS_80)
        self.assertIn("Item                    Qty      Rate     Amount", t)
        self.assertNotIn("Subtotal", t)

    def test_full_layout_unchanged_without_the_key(self):
        j = job("bill_compact")
        j["payload"].pop("layout")
        t = text(j)
        for full in ("State: Kerala, Code: 32", "Order #ORD-0001", "Subtotal", "Total GST",
                     "Reverse charge: No", "FSSAI Lic. No. 11322999000123", "Thank you"):
            self.assertIn(full, t)

    def test_adjustment_brings_back_subtotal(self):
        j = job("bill_compact")
        j["payload"]["discount_amount"] = "20.00"
        t = text(j)
        self.assertIn("Subtotal", t)
        self.assertIn("Discount", t)

    def test_shop_message_prints_after_a_rule(self):
        j = job("bill_compact")
        j["payload"]["footer"] = "Visit again"
        lines = text(j).splitlines()
        i = lines.index("          Visit again")
        self.assertEqual(lines[i - 1], "-" * 32)

    def test_several_rates_name_their_taxable_value(self):
        j = job("bill_compact")
        row = dict(j["payload"]["tax_summary"][0])
        j["payload"]["tax_summary"].append(dict(row, rate="18", cgst_rate="9", sgst_rate="9",
                                                taxable_value="21.18", cgst_amount="1.91",
                                                sgst_amount="1.91"))
        doc = build_job(j)
        assert_fits(self, doc)
        t = to_text(doc)
        self.assertIn("CGST 2.5% on 747.62        18.69", t)
        self.assertIn("SGST 9% on 21.18            1.91", t)

    def test_igst_row(self):
        j = job("bill_compact")
        row = j["payload"]["tax_summary"][0]
        row.update(igst_rate="5", igst_amount="37.38", cgst_amount="0.00", sgst_amount="0.00")
        j["payload"]["inter_state"] = True
        t = text(j)
        self.assertIn("IGST 5%                    37.38", t)
        self.assertNotIn("CGST", t)

    def test_buyer_gstin_keeps_sac(self):
        j = job("bill_compact")
        j["payload"]["buyer"] = {"name": "Acme LLP", "gstin": "32AAACA1234A1Z5", "address": "",
                                 "phone": ""}
        self.assertIn("SAC 996331 (all items)", text(j))

    def test_line_with_its_own_rate(self):
        j = job("bill_compact")
        j["payload"]["lines"][2]["tax_rate"] = "18"
        lines = text(j).splitlines()
        i = lines.index("Mint lime       1   35.00  35.00")
        self.assertEqual(lines[i + 1], "  GST 18%")
        self.assertNotIn("  1 x 35.00", lines)

    def test_short_upi_block(self):
        j = job("bill_compact_prebill")
        j["payload"]["upi_qr"] = job("bill_prebill")["payload"]["upi_qr"]
        t = text(j)
        self.assertIn("Scan to pay", t)
        self.assertIn("UPI ID: democafe@okaxis", t)
        self.assertNotIn("No QR?", t)
        self.assertNotIn("Amount:", t)
        self.assertIn(QR_STORE, render_job(j))

    def test_part_payment_shows_the_balance(self):
        j = job("bill_compact_prebill")
        j["payload"].update(payments=[{"method": "upi", "amount": "500.00", "reference": ""}],
                            amount_paid="500.00", amount_due="285.00")
        t = text(j)
        self.assertIn("Paid - UPI                500.00", t)
        self.assertIn("Balance due               285.00", t)

    def test_composition_legend_prints(self):
        j = job("bill_compact")
        j["payload"]["legend"] = "Composition taxable person, not eligible to collect tax"
        self.assertIn("Composition taxable person", text(j))


class CreditNoteAndZTests(unittest.TestCase):
    def test_credit_note(self):
        t = text(job("credit_note"))
        for needle in ("CREDIT NOTE", "CN2627-0002", "Against invoice:", "2627-0045",
                       "Reason: Quality complaint - Cold", "Refund: Cash", "CREDIT TOTAL",
                       "GSTIN: 32ABCDE1234F1Z9", "Approved by: owner"):
            self.assertIn(needle, t)
        self.assertTrue(any(l.startswith("CGST   2.5%") for l in t.splitlines()))

    def test_credit_note_place_of_supply_dict(self):
        j = job("credit_note")
        j["payload"]["place_of_supply"] = {"state_code": "29", "state_name": "Karnataka"}
        self.assertIn("Place of supply: Karnataka (29)", text(j))

    def test_credit_note_duplicate(self):
        j = job("credit_note")
        j["payload"]["is_duplicate"] = True
        j["payload"]["reprint_count"] = 2
        self.assertEqual(text(j).splitlines()[0].strip(), "** DUPLICATE **")

    def test_z_report(self):
        t = text(job("z_report"))
        for needle in ("Z REPORT #3", "Business date:", "NET SALES", "GST BY RATE", "PAYMENTS",
                       "REFUNDS (CREDIT NOTES)", "Expected cash", "Counted cash", "Variance",
                       "500 x 4", "Milk and vegetables", "FORCE CLOSED", "Manager signature"):
            self.assertIn(needle, t)

    def test_unknown_kind_guess_from_payload(self):
        j = job("credit_note")
        j["kind"] = "something_new"
        self.assertIn("CREDIT NOTE", text(j))
        self.assertIn("Unknown job kind", text({"kind": "label", "payload": {}}))


class KotTests(unittest.TestCase):
    def test_new_kot(self):
        t = text(job("kot_new"))
        self.assertIn("Kot No ORD-0077", t)
        self.assertIn("Table T3", t)
        self.assertIn("Ada pradhaman [A]", t)
        self.assertIn("> Less spicy", t)
        self.assertNotIn("ADD-ON", t)
        self.assertTrue(any(l.startswith("Total Qty") and l.endswith("3") for l in t.splitlines()))

    def test_addon_kot(self):
        t = text(job("kot_addon"))
        self.assertEqual(t.splitlines()[0].strip(), "** ADD-ON **")
        self.assertIn("Kot No ORD-0077-2", t)

    def test_cancel_kot(self):
        t = text(job("kot_cancel"))
        self.assertEqual(t.splitlines()[0].strip(), "*** CANCEL KOT ***")
        self.assertTrue(any(l.startswith("1 Beef fry") and l.endswith("-1") for l in t.splitlines()))
        self.assertIn("Reason: Guest changed mind", t)

    def test_legacy_kot_and_tall_table_resets_spacing(self):
        legacy = {"kind": "kot", "payload": {"order_number": "9", "table_label": "Takeaway",
                                             "lines": [{"name": "Tea", "quantity": "1.000"}]}}
        t = text(legacy)
        self.assertIn("TAKEAWAY", t)
        self.assertTrue(any(l.startswith("1 Tea") and l.endswith(" 1") for l in t.splitlines()))
        data = render_job(legacy)
        self.assertIn(b"\x1b\x32\x1b\x61\x01\x1d\x21\x01TAKEAWAY", data)

    def test_line_cancelled_flag_in_mixed_kot(self):
        j = job("kot_new")
        j["payload"]["lines"][1]["cancelled"] = True
        t = text(j)
        self.assertIn("2 X Banana chips", t)
        self.assertIn("** CANCELLED **", t)

    def test_crossed_rows_stay_out_of_total_qty(self):
        """Full-order supplier slip (print-jobs.md § Supplier printer): the crossed row came
        off the tray, so Total Qty counts only what is left."""
        j = job("kot_new")
        lines = j["payload"]["lines"]
        expected = sum(float(r["quantity"]) for r in lines[:1] + lines[2:])
        lines[1]["cancelled"] = True
        total = next(ln for ln in text(j).splitlines() if ln.startswith("Total Qty"))
        self.assertEqual(float(total.split()[-1]), expected)


class StationKotTests(unittest.TestCase):
    def test_station_header_is_first_and_big(self):
        doc = build_job(job("kot_bar"))
        first = next(op for op in doc.ops if op[0] == "text")
        self.assertEqual(first[1], "BAR")
        self.assertEqual(first[4], "big")
        t = text(job("kot_bar"))
        self.assertEqual(t.splitlines()[0].strip(), "B A R")
        self.assertIn("Kot No ORD-0081", t)
        self.assertIn("[B]", t)
        self.assertIn("> No ice", t)

    def test_legacy_kot_has_no_station_header(self):
        self.assertEqual(text(job("kot_new")).splitlines()[0].strip()[:6], "Kot No")

    def test_per_station_layout(self):
        layout = {
            "default": {"show_seat": False},
            "bar": {"big_items": True, "show_notes": False, "copies": 2, "show_station": False},
        }
        doc = build_job(job("kot_bar"), kot_layout=layout)
        assert_fits(self, doc)
        t = to_text(doc)
        self.assertNotIn("BAR", t.splitlines()[0])
        self.assertNotIn("[B]", t)
        self.assertNotIn("No ice", t)
        self.assertEqual(sum(1 for op in doc.ops if op[0] == "cut"), 2)
        items = [op for op in doc.ops if op[0] == "text" and op[1].startswith("1 Fresh")]
        self.assertTrue(items and all(op[4] == "tall" for op in items))
        # the kitchen station only gets the default part
        kitchen = copy.deepcopy(job("kot_bar"))
        kitchen["payload"]["station_code"] = "kitchen"
        kitchen["payload"]["station_name"] = "Kitchen"
        t2 = to_text(build_job(kitchen, kot_layout=layout))
        self.assertTrue(t2.splitlines()[0].strip().startswith("K I T"))
        self.assertNotIn("[B]", t2)
        self.assertIn("No ice", t2)

    def test_layout_defaults_and_clamps(self):
        self.assertEqual(resolve_kot_layout(None)["copies"], 1)
        self.assertEqual(resolve_kot_layout({"default": {"copies": 9}})["copies"], 3)
        self.assertEqual(resolve_kot_layout({"default": {"copies": "x"}})["copies"], 1)
        self.assertTrue(resolve_kot_layout("junk")["show_station"])


class DrawerKickTests(unittest.TestCase):
    def test_escpos_pulse_bytes(self):
        self.assertEqual(escpos_drawer(0, 100, 500), b"\x1b\x70\x00\x32\xfa")
        self.assertEqual(escpos_drawer(1, 50, 9999), b"\x1b\x70\x01\x19\xff")
        self.assertEqual(escpos_drawer("x", "bad", 0), b"\x1b\x70\x00\x32\x01")

    def test_drawer_job_pulses_without_paper(self):
        for name in DRAWER:
            with self.subTest(name=name):
                data = render_job(job(name))
                self.assertTrue(data.startswith(b"\x1b\x40\x1b\x70"))
                self.assertNotIn(b"\x1d\x56", data)  # no cut
                self.assertEqual(len(data), 7)  # ESC @ + ESC p m t1 t2 only
        self.assertEqual(render_job(job("drawer_no_sale"))[4], 1)  # pin 5

    def test_drawer_preview(self):
        t = text(job("drawer_no_sale"))
        self.assertIn("[OPEN DRAWER pin 5 100/500ms]", t)
        self.assertIn("No sale: Change for guest", t)
        t = text(job("drawer_cash"), cols=COLS_80)
        self.assertIn("Cash payment MM/26-27/000123 250.00", t)
        for line in t.splitlines():
            self.assertLessEqual(len(line), COLS_80)

    def test_guess_drawer_kind_from_bare_payload(self):
        self.assertEqual(preview_mod.guess_kind(job("drawer_cash")["payload"]), "drawer_kick")


class ModifierTests(unittest.TestCase):
    """Agent 0.5.0 — modifiers.md: '  + Name' under the item (KOT), with price on bills."""

    def test_kot_prints_modifiers_under_item_before_note(self):
        out = text(job("kot_modifiers"))
        lines = out.splitlines()
        i = next(n for n, ln in enumerate(lines) if ln.startswith("1 Dosa (Masala) [A]"))
        self.assertEqual(lines[i + 1:i + 5], [
            "  + Medium spice", "  + Extra cheese", "  + Extra chutney", "  > Crispy",
        ])
        self.assertIn("  + Extra spicy", out)
        # a line without modifiers prints nothing extra
        j = next(n for n, ln in enumerate(lines) if ln.startswith("3 Banana chips"))
        self.assertTrue(lines[j + 1].startswith("----"))
        self.assertNotIn("(0.00)", out)

    def test_kot_modifiers_follow_big_items_and_fit(self):
        j = job("kot_modifiers")
        layout = resolve_kot_layout({"default": {"big_items": True}})
        doc = build_kot(j["payload"], cols=COLS_58, layout=layout)
        mods = [op for op in doc.ops if op[0] == "text" and op[1].startswith("  + ")]
        self.assertTrue(mods)
        self.assertTrue(all(op[4] == "tall" and not op[3] for op in mods))  # tall, not bold
        assert_fits(self, doc)

    def test_cancel_kot_keeps_modifiers(self):
        j = copy.deepcopy(job("kot_cancel"))
        j["payload"]["lines"][0]["modifiers"] = ["Mild spice", "Egg"]
        out = text(j)
        self.assertIn("*** CANCEL KOT ***", out)
        self.assertIn("  + Mild spice", out)
        self.assertIn("  + Egg", out)

    def test_kot_modifier_limits_and_wrapping(self):
        j = copy.deepcopy(job("kot_new"))
        j["payload"]["lines"][0]["modifiers"] = [f"Topping {i:02d} " + "x" * 60 for i in range(15)]
        for cols in (COLS_58, COLS_80):
            doc = build_job(j, cols=cols)
            assert_fits(self, doc)
            out = to_text(doc)
            self.assertEqual(out.count("  + Topping"), 12)  # max 12 per line
            self.assertNotIn("Topping 12", out)
            # names are cut at 40 chars ("Topping NN " + 29 x); wrapped rows continue
            # indented under the name
            joined = out.replace("\n    ", "")
            self.assertIn("x" * 29, joined)
            self.assertNotIn("x" * 30, joined)

    def test_bill_modifiers_with_price_only_when_positive(self):
        for cols in (COLS_58, COLS_80):
            out = text(job("bill_modifiers"), cols=cols)
            self.assertIn("  + Extra cheese (20.00)", out)
            self.assertIn("  + Medium spice\n", out)
            self.assertIn("  + Extra chutney\n", out)
            self.assertNotIn("(0.00)", out)
            # amounts come from the server only (rate already includes the add-ons)
            self.assertIn("220.00", out)
        narrow = text(job("bill_modifiers")).splitlines()
        i = narrow.index("  + Medium spice")
        self.assertEqual(narrow[i - 1], "Dosa (Masala)   2  110.00 220.00")  # 1.2.5: + Rate
        self.assertTrue(narrow[i + 3].startswith("Chicken roast   1  130.00"))
        self.assertEqual(narrow[i + 4], "  (Half)")

    def test_credit_note_prints_modifiers(self):
        j = copy.deepcopy(job("credit_note"))
        j["payload"]["lines"][0]["modifiers"] = [{"name": "Extra cheese", "price": "20.00"}]
        for cols in (COLS_58, COLS_80):
            doc = build_job(j, cols=cols)
            assert_fits(self, doc)
            self.assertIn("  + Extra cheese (20.00)", to_text(doc))

    def test_old_payloads_without_modifiers_unchanged(self):
        for name in ("kot_new", "bill_gst", "credit_note"):
            with self.subTest(name=name):
                self.assertNotIn("  + ", text(job(name)))
        j = copy.deepcopy(job("kot_new"))
        j["payload"]["lines"][0]["modifiers"] = None
        self.assertNotIn("  + ", text(j))
        j["payload"]["lines"][0]["modifiers"] = ["", None, "Egg"]
        self.assertEqual(text(j).count("  + "), 1)


class KitchenNoteTests(unittest.TestCase):
    """Agent 0.5.0 — kitchen-notes.md: notes up to 80 chars, wrapped, '  > ' prefix."""

    NOTE_80 = "Less spicy, No onion, No coconut, Extra spicy · for the kid at the window seat 2"

    def _note_rows(self, out: str) -> list[str]:
        lines = out.splitlines()
        i = next(n for n, ln in enumerate(lines) if ln.startswith("  > "))
        rows = [lines[i]]
        for ln in lines[i + 1:]:
            if not ln.startswith("    "):
                break
            rows.append(ln)
        return rows

    def test_real_payload_wraps_under_the_item(self):
        narrow = text(job("kot_notes")).splitlines()
        i = next(n for n, ln in enumerate(narrow) if ln.startswith("1 Dosa (Masala)"))
        self.assertEqual(narrow[i + 1:i + 4], [
            "  + Mild spice", "  > Less spicy, No onion - for", "    kid",  # "·" -> "-" (ASCII)
        ])
        j = next(n for n, ln in enumerate(narrow) if ln.startswith("2 Chicken Biryani [B]"))
        self.assertEqual(narrow[j + 1:j + 4], [
            "  > No coconut, Extra spicy,", "    Parcel - pack the raita and", "    salad separately pls",
        ])
        k = next(n for n, ln in enumerate(narrow) if ln.startswith("3 Chicken Biryani"))
        self.assertTrue(narrow[k + 1].startswith("----"))  # no note -> nothing printed
        wide = text(job("kot_notes"), cols=COLS_80)
        self.assertIn("  > Less spicy, No onion - for kid\n", wide)

    def test_80_chars_print_whole_and_fit(self):
        j = copy.deepcopy(job("kot_new"))
        j["payload"]["lines"][0]["kitchen_note"] = self.NOTE_80
        for cols in (COLS_58, COLS_80):
            with self.subTest(cols=cols):
                doc = build_job(j, cols=cols)
                assert_fits(self, doc)
                rows = self._note_rows(to_text(doc))
                self.assertGreater(len(rows), 1)  # wrapped
                joined = " ".join(r[4:] for r in rows)
                self.assertEqual(joined, self.NOTE_80.replace("·", "-"))  # nothing cut at 40

    def test_longer_than_80_is_cut_and_old_40_cut_is_gone(self):
        j = copy.deepcopy(job("kot_new"))
        j["payload"]["lines"][0]["kitchen_note"] = "a" * 60 + "b" * 20 + "CUT"
        out = text(j, cols=COLS_80)
        joined = "".join(r[4:] for r in self._note_rows(out))
        self.assertEqual(joined, "a" * 60 + "b" * 20)
        self.assertNotIn("CUT", out)
        # transliteration expands after the 80-char cut, never loses the end of the note
        j["payload"]["lines"][0]["kitchen_note"] = "Rs" + "₹" * 77 + "!"
        joined = "".join(r[4:] for r in self._note_rows(text(j, cols=COLS_80)))
        self.assertTrue(joined.endswith("Rs.!"))

    def test_note_follows_big_items_and_show_notes(self):
        j = copy.deepcopy(job("kot_notes"))
        doc = build_kot(j["payload"], cols=COLS_58, layout=resolve_kot_layout({"default": {"big_items": True}}))
        notes = [op for op in doc.ops if op[0] == "text" and op[1].startswith(("  > ", "    "))]
        self.assertTrue(notes)
        self.assertTrue(all(op[4] == "tall" and not op[3] for op in notes))  # tall, not bold
        assert_fits(self, doc)
        hidden = build_kot(j["payload"], cols=COLS_58, layout=resolve_kot_layout({"default": {"show_notes": False}}))
        self.assertNotIn("  > ", to_text(hidden))
        self.assertIn("  + Mild spice", to_text(hidden))

    def test_cancel_and_move_slips_print_the_note(self):
        j = copy.deepcopy(job("kot_cancel"))
        j["payload"]["lines"][0]["kitchen_note"] = "No onion"
        self.assertIn("  > No onion", text(j))
        m = copy.deepcopy(job("kot_move"))
        m["payload"]["lines"][0]["kitchen_note"] = self.NOTE_80
        for cols in (COLS_58, COLS_80):
            doc = build_job(m, cols=cols)
            assert_fits(self, doc)
            joined = " ".join(r[4:] for r in self._note_rows(to_text(doc)))
            self.assertEqual(joined, self.NOTE_80.replace("·", "-"))
        layout = {"default": {"show_notes": False}}
        self.assertNotIn("  > ", to_text(build_job(m, kot_layout=layout)))
        # move payloads from servers without the key print as before
        self.assertNotIn("  > ", text(job("kot_move")))

    def test_odd_values(self):
        j = copy.deepcopy(job("kot_new"))
        for value in (None, "", "   ", "\n\t"):
            j["payload"]["lines"][0]["kitchen_note"] = value
            with self.subTest(value=value):
                self.assertNotIn("  > ", text(j))
        del j["payload"]["lines"][0]["kitchen_note"]
        self.assertNotIn("  > ", text(j))


class LineDiscountTests(unittest.TestCase):
    """Agent 0.5.0 — line-discounts.md: adjustment row under the item, totals rows before the
    bill discount, COMPLIMENTARY - NO CHARGE banner, Z report keys."""

    def test_adjustment_row_under_each_item(self):
        for cols in (COLS_58, COLS_80):
            with self.subTest(cols=cols):
                lines = text(job("bill_line_discounts"), cols=cols).splitlines()
                k = next(j for j, ln in enumerate(lines) if ln.startswith("  Complimentary"))
                nc = lines[k]
                self.assertTrue(nc.endswith("-220.00"))
                self.assertEqual(len(nc), cols)
                if cols == COLS_80:
                    self.assertTrue(nc.startswith("  Complimentary (Staff meal)"))
                else:  # 58 mm: the reason moves to its own row
                    self.assertEqual(lines[k + 1], "    (Staff meal)")
                pct = next(ln for ln in lines if "Discount 10% (Regular)" in ln)
                self.assertTrue(pct.startswith("  ") and pct.endswith("-22.00"))
                fixed = next(ln for ln in lines if "Discount (Birthday)" in ln)
                self.assertTrue(fixed.endswith("-20.00"))
                # under its own item, after the qty x rate detail (58) / item row (80)
                i = lines.index(pct)
                item_row = next(j for j in range(i, -1, -1) if lines[j].startswith("Chicken"))
                self.assertLessEqual(i - item_row, 2)
                # an undiscounted line prints no adjustment
                g = next(j for j, ln in enumerate(lines) if ln.startswith("Ghee rice"))
                self.assertNotIn("Discount", " ".join(lines[g:g + 2]))

    def test_totals_rows_come_before_the_bill_discount(self):
        t = text(job("bill_line_discounts"))
        lines = t.splitlines()

        def at(prefix):
            return next(i for i, ln in enumerate(lines) if ln.startswith(prefix))

        order = [at(x) for x in ("Subtotal", "Item discounts", "Complimentary", "Discount (Loyalty)",
                                 "Taxable value", "B I L L   A M O U N T")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(order[1:4], [order[0] + 1, order[0] + 2, order[0] + 3])
        self.assertTrue(lines[order[1]].endswith("-42.00"))
        self.assertTrue(lines[order[2]].endswith("-220.00"))
        self.assertNotIn("COMPLIMENTARY - NO CHARGE", t)

    def test_no_charge_banner_and_zero_total(self):
        doc = build_job(job("bill_no_charge"))
        banner = next(op for op in doc.ops if op[0] == "text" and op[1] == "COMPLIMENTARY - NO CHARGE")
        self.assertEqual((banner[2], banner[3], banner[4]), ("c", True, "tall"))
        t = to_text(doc)
        self.assertEqual(t.splitlines()[0].strip(), "COMPLIMENTARY - NO CHARGE")
        self.assertIn("Rupees Zero Only", t)
        self.assertEqual(total_amount(t.splitlines()), "0.00")
        self.assertEqual(t.count("    (Owner's guest)"), 2)  # reason row under each item (58 mm)
        self.assertEqual(to_text(build_job(job("bill_no_charge"), cols=COLS_80)).count(
            "Complimentary (Owner's guest)"), 2)
        self.assertNotIn("Balance due", t)

    def test_old_and_odd_payloads(self):
        for name in ("bill_gst", "bill_modifiers", "bill_prebill"):
            with self.subTest(name=name):
                t = text(job(name))
                self.assertNotIn("Item discounts", t)
                self.assertNotIn("Complimentary", t)
        j = copy.deepcopy(job("bill_gst"))
        j["payload"]["lines"][0]["discount"] = {"type": "bogus", "amount": "5.00"}
        j["payload"]["lines"][1 if len(j["payload"]["lines"]) > 1 else 0]["discount"] = "nc"
        self.assertNotIn("-5.00", text(j))
        j = copy.deepcopy(job("bill_line_discounts"))
        j["payload"]["lines"][1]["discount"]["reason"] = "Guest complained the curry was cold " * 3
        for cols in (COLS_58, COLS_80):
            doc = build_job(j, cols=cols)
            assert_fits(self, doc)
            self.assertIn("-220.00", to_text(doc))
        j["payload"]["lines"][1]["discount"]["reason"] = ""
        self.assertIn("  Complimentary ", text(j))

    def test_z_report_prints_item_discount_and_complimentary(self):
        t = text(job("z_report_discounts"))
        for needle in ("Discounted bills", "Bill discounts", "Item discounts", "Complimentary (3 items)",
                       "590.00", "42.00", "NET SALES"):
            self.assertIn(needle, t)
        old = text(job("z_report"))
        self.assertIn("Discounts (1 bills)", old)
        self.assertNotIn("Item discounts", old)


class PackingChargeTests(unittest.TestCase):
    """Agent 0.5.0 — packing-charge.md: "Packing charge" totals row after the service charge
    (only when > 0) on bills, and on the Z / X report."""

    def _rows(self, j, cols=COLS_58):
        lines = text(j, cols=cols).splitlines()

        def at(prefix):  # double-size rows print with a space after every letter
            key = prefix.replace(" ", "")
            return next(i for i, ln in enumerate(lines) if ln.replace(" ", "").startswith(key))

        return lines, at

    def test_bill_row_after_discount_before_taxable_value(self):
        for cols in (COLS_58, COLS_80):
            with self.subTest(cols=cols):
                lines, at = self._rows(job("bill_packing"), cols)
                order = [at(x) for x in ("Subtotal", "Discount (Regular)", "Packing charge",
                                         "Taxable value", "BILL AMOUNT")]
                self.assertEqual(order, sorted(order))
                self.assertEqual(order[2], order[1] + 1)
                self.assertEqual(order[3], order[2] + 1)
                row = lines[order[2]]
                self.assertTrue(row.endswith("25.00"))
                self.assertEqual(len(row), cols)
                self.assertTrue(lines[order[3]].endswith("655.00"))
                self.assertEqual(total_amount(lines), "688.00")
                self.assertEqual(sum(ln.startswith("Packing charge") for ln in lines), 1)  # totals only

    def test_bill_row_follows_the_service_charge(self):
        j = copy.deepcopy(job("bill_packing"))
        p = j["payload"]
        p["service_charge"] = {"applied": True, "label": "Service charge (voluntary)", "type": "percent",
                               "value": "5.00", "amount": "31.50"}
        p["service_charge_amount"] = "31.50"
        lines, at = self._rows(j)
        self.assertEqual(at("Packing charge"), at("Service charge (voluntary)") + 1)
        legacy = copy.deepcopy(j)
        del legacy["payload"]["service_charge"]  # legacy service_charge_amount key only
        lines, at = self._rows(legacy)
        self.assertEqual(at("Packing charge"), at("Service charge (voluntary)") + 1)

    def test_no_row_when_zero_or_missing(self):
        for name in ("bill_gst", "bill_modifiers", "bill_line_discounts", "bill_no_charge", "bill_prebill"):
            with self.subTest(name=name):
                self.assertNotIn("Packing charge", text(job(name)))
        j = copy.deepcopy(job("bill_packing"))
        j["payload"]["packing_charge_amount"] = "0.00"
        self.assertNotIn("Packing charge", text(j))
        j["payload"]["packing_charge_amount"] = None
        self.assertNotIn("Packing charge", text(j))
        j["payload"]["packing_charge_amount"] = "abc"
        self.assertNotIn("Packing charge", text(j))

    def test_z_report_row(self):
        lines, at = self._rows(job("z_report_packing"))
        self.assertEqual(at("Packing charge"), at("Service charge") + 1)
        self.assertEqual(at("Tax"), at("Packing charge") + 1)
        self.assertTrue(lines[at("Packing charge")].endswith("25.00"))
        for name in ("z_report", "z_report_discounts"):  # older snapshots / nothing packed
            with self.subTest(name=name):
                self.assertNotIn("Packing charge", text(job(name)))
        j = copy.deepcopy(job("z_report_packing"))
        j["payload"]["sales"]["packing"] = "0.00"
        self.assertNotIn("Packing charge", text(j))


class TableMoveTests(unittest.TestCase):
    """Agent 0.5.0 — table-moves.md: a move slip, never a KOT (nothing to cook)."""

    def test_move_slip_layout(self):
        doc = build_job(job("kot_move"))
        texts = [op for op in doc.ops if op[0] == "text"]
        self.assertEqual(texts[0][1], "** TABLE MOVE **")  # no station on an unrouted job
        self.assertTrue(texts[0][3])  # bold banner
        move = next(op for op in texts if "->" in op[1])
        self.assertEqual((move[1], move[2], move[3], move[4]), ("T7 -> T8", "c", True, "big"))
        t = to_text(build_job(job("kot_move"), cols=COLS_80))
        lines = t.splitlines()
        self.assertTrue(any(l.startswith("Kot No ORD-0080") and l.endswith("11:33 AM") for l in lines))
        self.assertTrue(any(l.startswith("1 Dosa (Masala) [A]") and l.endswith("2") for l in lines))
        self.assertIn("  + Medium spice", lines)
        self.assertIn("  + Extra spicy", lines)
        self.assertTrue(any(l.startswith("Moved Qty") and l.endswith("4") for l in lines))
        self.assertIn("Deliver to T8 - do not cook again", t)
        for kot_word in ("ADD-ON", "CANCEL", "Table T8", "Total Qty", "Now on"):
            self.assertNotIn(kot_word, t)
        self.assertEqual(sum(1 for op in doc.ops if op[0] == "cut"), 1)

    def test_station_header_and_new_ticket_number(self):
        doc = build_job(job("kot_move_bar"))
        first = next(op for op in doc.ops if op[0] == "text")
        self.assertEqual((first[1], first[4]), ("BAR", "big"))
        t = text(job("kot_move_bar"))
        self.assertIn("** TABLE MOVE **", t.splitlines()[1])
        self.assertIn("Now on ORD-0081", t)
        self.assertTrue(any(l.startswith("1 Lime soda") for l in t.splitlines()))

    def test_station_layout_applies(self):
        layout = {"bar": {"big_items": True, "show_station": False, "copies": 2}}
        doc = build_job(job("kot_move_bar"), kot_layout=layout)
        assert_fits(self, doc)
        self.assertEqual(next(op for op in doc.ops if op[0] == "text")[1], "** TABLE MOVE **")
        items = [op for op in doc.ops if op[0] == "text" and op[1].startswith("1 Lime")]
        self.assertTrue(items and all(op[4] == "tall" for op in items))
        self.assertEqual(sum(1 for op in doc.ops if op[0] == "cut"), 2)

    def test_long_joined_labels_and_missing_fields_fit(self):
        p = {"from_table": "T10+T11+T12+T13", "to_table": "Terrace-22+T14", "lines": [
            {"name": "Kerala meals " * 4, "quantity": "1.500", "seat": "B",
             "modifiers": ["x" * 70] * 14},
        ]}
        for cols in (COLS_58, COLS_80):
            doc = build_kot_move(p, cols=cols)
            assert_fits(self, doc)
        t = text({"kind": "kot_move", "payload": p})
        self.assertIn("Moved Qty", t)
        self.assertEqual(t.count("  + "), 12)
        bare = build_kot_move({})
        big = [op[1] for op in bare.ops if op[0] == "text" and op[4] == "big"]
        self.assertEqual(" ".join(big), "Takeaway -> Takeaway")  # wrapped at 16 big cols
        self.assertIn("Deliver to Takeaway", to_text(bare))

    def test_escpos_big_move_line(self):
        data = render_job(job("kot_move"))
        self.assertIn(b"\x1b\x61\x01\x1b\x45\x01\x1d\x21\x11T7 -> T8\n", data)

    def test_guess_and_preview(self):
        self.assertEqual(preview_mod.guess_kind(job("kot_move")["payload"]), "kot_move")
        j = job("kot_move")
        j["kind"] = "some_future_kind"
        self.assertIn("** TABLE MOVE **", text(j))
        tmp = FIX.parent / "_tmp_move.json"
        try:
            tmp.write_text(json.dumps(job("kot_move")["payload"]), encoding="utf-8")
            self.assertIn("Deliver to T8", preview_mod.preview(tmp, width=80))
        finally:
            tmp.unlink(missing_ok=True)


class TokenTests(unittest.TestCase):
    """Agent 0.5.0 — takeaway-tokens.md: ``TOKEN 23`` (double size, bold, centred) at the
    top of KOT / ADD-ON / CANCEL / move slips and under the bill header."""

    def _texts(self, doc):
        return [op for op in doc.ops if op[0] == "text"]

    def test_kot_starts_with_the_token(self):
        doc = build_job(job("kot_token"))
        first = self._texts(doc)[0]
        self.assertEqual(first[1:], ("TOKEN 1", "c", True, "big"))
        lines = text(job("kot_token")).splitlines()
        self.assertEqual(lines[0].strip(), "T O K E N   1")
        self.assertTrue(lines[1].startswith("Kot No ORD-0093"))
        self.assertEqual(lines[2].strip(), "TAKEAWAY")  # table label kept under it
        self.assertIn(b"\x1b\x61\x01\x1b\x45\x01\x1d\x21\x11TOKEN 1\n", render_job(job("kot_token")))

    def test_station_header_then_token_then_banner(self):
        for kot_type, banner in (("addon", "** ADD-ON **"), ("cancel", "*** CANCEL KOT ***")):
            with self.subTest(kot_type=kot_type):
                j = copy.deepcopy(job("kot_token"))
                j["payload"].update(kot_type=kot_type, is_addon=kot_type == "addon",
                                    station_name="Kitchen", station_code="kitchen")
                texts = [op[1] for op in self._texts(build_job(j))]
                self.assertEqual(texts[:3], ["KITCHEN", "TOKEN 1", banner])
                layout = {"kitchen": {"show_station": False}}
                texts = [op[1] for op in self._texts(build_job(j, kot_layout=layout))]
                self.assertEqual(texts[:2], ["TOKEN 1", banner])

    def test_move_slip_shows_the_token_of_the_ticket(self):
        texts = [op for op in self._texts(build_job(job("kot_move_token")))]
        self.assertEqual(texts[0][1:], ("TOKEN 2", "c", True, "big"))
        self.assertEqual(texts[1][1], "** TABLE MOVE **")
        t = text(job("kot_move_token"))
        self.assertIn("Now on ORD-0095", t)
        self.assertIn("Deliver to Takeaway", t)

    def test_bill_token_under_the_header(self):
        for cols in (COLS_58, COLS_80):
            with self.subTest(cols=cols):
                lines = text(job("bill_token"), cols=cols).splitlines()
                i = next(n for n, ln in enumerate(lines) if ln.strip() == "TAX INVOICE")
                self.assertEqual(lines[i + 1].strip(), "T O K E N   1")
                self.assertTrue(lines[i + 2].startswith("Invoice No:"))
                self.assertEqual(sum("T O K E N" in ln for ln in lines), 1)
        big = [op for op in self._texts(build_job(job("bill_token"))) if op[1] == "TOKEN 1"]
        self.assertEqual([op[1:] for op in big], [("TOKEN 1", "c", True, "big")])

    def test_no_token_without_one(self):
        for name in ("kot_new", "kot_bar", "kot_notes", "kot_move", "kot_move_bar",
                     "bill_gst", "bill_packing", "bill_no_charge", "bill_line_discounts"):
            with self.subTest(name=name):  # older payloads / dine-in: unchanged
                self.assertNotIn("T O K E N", text(job(name)))
        for name in ("kot_token", "bill_token", "kot_move_token"):
            with self.subTest(name=name, hidden=True):
                j = copy.deepcopy(job(name))
                j["payload"]["token_label"] = ""  # server: moved to a table → hidden
                self.assertNotIn("T O K E N", text(j))
                j["payload"].update(token_number=None, token_label=None)
                self.assertNotIn("T O K E N", text(j))
        j = copy.deepcopy(job("kot_token"))
        j["payload"]["token_label"] = ""
        self.assertEqual(text(j).splitlines()[0][:6], "Kot No")

    def test_parcel_contact_under_the_token(self):
        # 1.2.9 — takeaway-tokens.md § Parcel contact: bold, centred, right under TOKEN.
        for name in ("kot_token", "bill_token", "kot_move_token"):
            for cols in (COLS_58, COLS_80):
                with self.subTest(name=name, cols=cols):
                    j = copy.deepcopy(job(name))
                    j["payload"].update(parcel_name="Rahul", parcel_phone="+91 98470 12345")
                    ops = self._texts(build_job(j, cols=cols))
                    i = next(n for n, op in enumerate(ops) if op[1].startswith("TOKEN "))
                    self.assertEqual(ops[i + 1][1:], ("Rahul - +91 98470 12345", "c", True, "n"))

    def test_parcel_contact_without_a_token_and_odd_values(self):
        j = copy.deepcopy(job("bill_gst"))
        j["payload"].update(parcel_name="", parcel_phone="9847012345")
        self.assertIn("9847012345", text(j))
        j["payload"].update(parcel_name="\u0d30\u0d3e\u0d39\u0d41\u0d7d", parcel_phone="")
        self.assertNotIn("???", text(j))  # Malayalam the printer can't show is left out
        for name in ("kot_new", "bill_gst", "kot_move"):
            with self.subTest(name=name):  # "" from the server prints like an older payload
                j = copy.deepcopy(job(name))
                j["payload"].update(parcel_name="", parcel_phone="")
                self.assertEqual(text(j), text(job(name)))

    def test_odd_values_and_widths(self):
        def first_big(payload_update):
            j = copy.deepcopy(job("kot_token"))
            j["payload"].update(payload_update)
            big = [op[1] for op in self._texts(build_job(j)) if op[4] == "big"]
            return big[0] if big else ""

        self.assertEqual(first_big({"token_number": "23", "token_label": "Token 23"}), "TOKEN 23")
        self.assertEqual(first_big({"token_number": True, "token_label": None}), "")
        self.assertEqual(first_big({"token_number": 0, "token_label": None}), "")
        self.assertEqual(first_big({"token_number": "abc", "token_label": "Token 7"}), "TOKEN 7")
        self.assertEqual(first_big({"token_number": 9999}), "TOKEN 9999")  # no label key
        for name in ("kot_token", "bill_token", "kot_move_token"):
            j = copy.deepcopy(job(name))
            j["payload"].update(token_number=123456789, token_label="Token 123456789")
            for cols in (COLS_58, COLS_80):
                with self.subTest(name=name, cols=cols):
                    assert_fits(self, build_job(j, cols=cols))

    def test_custom_takeaway_label_is_not_a_table(self):
        j = copy.deepcopy(job("kot_token"))
        j["payload"]["table_label"] = "Parcel · Ali"
        lines = text(j).splitlines()
        self.assertEqual(lines[2].strip(), "Parcel - Ali")
        j["payload"]["token_label"] = ""  # no token: legacy wording
        self.assertIn("Table Parcel - Ali", text(j))


class AgentConfigTests(unittest.TestCase):
    def _cfg(self, body: str):
        try:
            from meelmate_print.config import load_config
        except ImportError:  # PyYAML missing in a bare interpreter
            self.skipTest("PyYAML not installed")

        tmp = FIX.parent / "_tmp_config.yaml"
        try:
            tmp.write_text(body, encoding="utf-8")
            return load_config(tmp)
        finally:
            tmp.unlink(missing_ok=True)

    def test_station_config_and_poll_params(self):
        try:
            from meelmate_print.api import PrintApi
        except ImportError:  # requests missing in a bare interpreter
            self.skipTest("requests not installed")
        cfg = self._cfg(
            "token: t\nagent_id: Bar-PC\nstations: Kitchen, bar\nbranch: Main\n"
            "cash_drawer: false\nkot_layout:\n  bar: {big_items: true}\n"
        )
        self.assertEqual(cfg.stations, ["kitchen", "bar"])
        self.assertEqual(cfg.branch, "main")
        self.assertEqual(cfg.kot_layout["bar"]["big_items"], True)
        params = PrintApi(cfg).poll_params(limit=5)
        self.assertEqual(params["agent_id"], "bar-pc")
        self.assertEqual(params["stations"], "kitchen,bar")
        self.assertEqual(params["kinds"], "bill,kot,kot_move,credit_note,z_report,expense_voucher,sales_statement")  # drawer off
        self.assertEqual(params["status"], "pending")

    def test_defaults_are_catch_all_with_drawer(self):
        cfg = self._cfg("token: t\n")
        self.assertEqual(cfg.stations, [])
        self.assertTrue(cfg.cash_drawer)
        self.assertIn("drawer_kick", cfg.job_kinds())
        # 0.5.0 asks for table move slips; the server sends them to no one else
        self.assertIn("kot_move", cfg.job_kinds())
        # 1.2.8 asks for expense / salary vouchers (the server gate opens at 1.2.8)
        self.assertIn("expense_voucher", cfg.job_kinds())

    def test_version(self):
        try:
            from meelmate_print.config import AGENT_VERSION
        except ImportError:
            self.skipTest("PyYAML not installed")

        self.assertEqual(AGENT_VERSION, "1.3.0")


class CopiesTests(unittest.TestCase):
    """0.7.0: server ``copies`` (superadmin, print-jobs.md § Copies)."""

    @staticmethod
    def with_copies(name: str, copies) -> dict:
        j = copy.deepcopy(job(name))
        j["payload"]["copies"] = copies
        return j

    @staticmethod
    def cuts(doc: Doc) -> int:
        return sum(1 for op in doc.ops if op[0] == "cut")

    def test_no_copies_from_server_prints_once_without_labels(self):
        doc = build_job(job("bill_gst"))
        self.assertEqual(self.cuts(doc), 1)
        self.assertNotIn("FOR RECIPIENT", to_text(doc))

    def test_two_bill_copies_are_original_then_duplicate_for_supplier(self):
        doc = build_job(self.with_copies("bill_gst", 2))
        self.assertEqual(self.cuts(doc), 2)
        t = to_text(doc)
        self.assertEqual(t.count("ORIGINAL FOR RECIPIENT"), 1)
        self.assertEqual(t.count("DUPLICATE FOR SUPPLIER"), 1)
        self.assertLess(t.index("ORIGINAL FOR RECIPIENT"), t.index("DUPLICATE FOR SUPPLIER"))
        self.assertNotIn("** DUPLICATE **", t)  # that banner means reprint
        assert_fits(self, doc)
        self.assertEqual(self.cuts(build_job(self.with_copies("bill_gst", 3))), 3)
        self.assertIn("EXTRA COPY", to_text(build_job(self.with_copies("bill_gst", 3))))

    def test_reprint_prints_once(self):
        doc = build_job(self.with_copies("bill_duplicate", 2))
        self.assertEqual(self.cuts(doc), 1)
        self.assertNotIn("FOR RECIPIENT", to_text(doc))

    def test_bad_values_are_clamped_or_ignored(self):
        self.assertEqual(self.cuts(build_job(self.with_copies("bill_gst", 9))), 3)
        self.assertEqual(self.cuts(build_job(self.with_copies("bill_gst", 0))), 1)
        self.assertEqual(self.cuts(build_job(self.with_copies("bill_gst", "x"))), 1)
        self.assertEqual(self.cuts(build_job(self.with_copies("bill_gst", True))), 1)

    def test_server_copies_win_over_kot_layout(self):
        layout = {"default": {"copies": 3}}
        self.assertEqual(self.cuts(build_job(job("kot_new"), kot_layout=layout)), 3)
        self.assertEqual(self.cuts(build_job(self.with_copies("kot_new", 1), kot_layout=layout)), 1)
        self.assertEqual(self.cuts(build_job(self.with_copies("kot_move", 2))), 2)

    def test_credit_note_and_z_report_repeat(self):
        self.assertEqual(self.cuts(build_job(self.with_copies("credit_note", 2))), 2)
        self.assertEqual(self.cuts(build_job(self.with_copies("z_report", 2))), 2)

    def test_drawer_kick_ignores_copies(self):
        doc = build_job(self.with_copies("drawer_cash", 3))
        self.assertEqual(sum(1 for op in doc.ops if op[0] == "drawer"), 1)


class PreviewCliTests(unittest.TestCase):
    def test_cli_preview(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            preview_mod.main([str(FIX / "bill_igst.json"), "--width", "80"])
        out = buf.getvalue()
        self.assertIn("IGST", out)
        self.assertEqual(max(len(l) for l in out.splitlines()), COLS_80)

    def test_bare_payload_and_envelope(self):
        payload = copy.deepcopy(job("z_report")["payload"])
        tmp = FIX.parent / "_tmp_payload.json"
        try:
            tmp.write_text(json.dumps({"data": payload}), encoding="utf-8")
            self.assertEqual(preview_mod.load_job(tmp)["kind"], "z_report")
            self.assertIn("Z REPORT #3", preview_mod.preview(tmp, width=58))
        finally:
            tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()


def looked(name: str, look: str = "khamang", **payload) -> dict:
    """A fixture job as the server sends it since 2026-10-29 (receipt.md § Bill looks)."""
    j = job(name)
    j["payload"].update({"bill_look": look, "document_title": "BILL",
                         "brand_line": "Billing software: MeelMate", **payload})
    return j


BILL_FIXTURES = [n for n in ALL if n.startswith("bill_")]


class BillLookTests(unittest.TestCase):
    """Agent 1.2.0, receipt.md § Bill looks: Classic fixes, Khamang style, 2 cm before the cut."""

    def test_khamang_80mm_table_bill(self):
        lines = text(looked("bill_compact_table"), COLS_80).splitlines()
        self.assertEqual(lines[: lines.index("=" * 48) + 1], [
            "  D E M O   A R A B I C   R E S T A U R A N T",
            "                 MG Road, Kochi",
            "                 Ph: 9000000000",
            "             GSTIN: 32ABCDE1234F1Z9",
            "             FSSAI: 11322999000123",
            "-" * 48,
            "                    B I L L",
            "-" * 48,
            "BILL NO   2627-0001           TABLE  T4",
            "DATE      24-10-2026 11:40 PM",
            "=" * 48,
        ])
        tail = lines[lines.index("=" * 48) + 1:]
        self.assertEqual(tail[:20], [
            "Item                    Qty      Rate     Amount",  # 1.2.3: was Particulars
            "-" * 48,
            "CHICKEN MANDHI            3       160        480",
            "  (QUARTER)",
            "ALFAHAM (HALF)            1       270        270",
            "MINT LIME                 1        35         35",
            "-" * 48,
            "                     Taxable value        747.62",
            "                         CGST 2.5%         18.69",
            "                         SGST 2.5%         18.69",
            "",
            "B I L L   A M O U N T               7 8 5 . 0 0",
            "",
            "                       Paid by UPI        785.00",
            "                                   Ref: UPI-4418",
            "-" * 48,
            "            Thank You, Visit Again!",
            "",
            "           Billing software: MeelMate",
            "",
        ])

    def test_khamang_58mm_takeaway_prebill(self):
        lines = text(looked("bill_compact_prebill")).splitlines()
        self.assertEqual(lines[7:23], [  # under the 2-line shop name, the address and a rule
            "            B I L L",
            "         T O K E N   1",
            "-" * 32,
            "ORDER NO  ORD-0001",
            "DATE      24-10-2026 10:22 PM",
            "=" * 32,
            "Item            Qty  Rate Amount",  # 1.2.5: Rate on 58 mm too
            "-" * 32,
            "CHICKEN MANDHI    3   160    480",
            "  (QUARTER)",
            "ALFAHAM (HALF)    1   270    270",
            "MINT LIME         1    35     35",
            "-" * 32,
            "         Taxable value    747.62",
            "             CGST 2.5%     18.69",
            "             SGST 2.5%     18.69",
        ])
        self.assertEqual(total_amount(lines, "BILL AMOUNT"), "785.00")
        self.assertNotIn("BILL NO", "\n".join(lines))  # no bill number before payment

    def test_details_print_label_normal_value_bold(self):
        data = render_job(looked("bill_compact_table"), cols=COLS_80)
        self.assertIn(b"BILL NO   \x1b\x45\x012627-0001\x1b\x45\x00           TABLE  "
                      b"\x1b\x45\x01T4\x1b\x45\x00\n", data)
        self.assertIn(b"\x1d\x21\x11BILL AMOUNT", data.replace(b"\x1b\x45\x01", b""))

    def test_paise_keep_every_row_in_paise(self):
        j = looked("bill_compact_table")
        j["payload"]["lines"][2].update(unit_price="35.50", amount="35.50")
        lines = text(j, COLS_80).splitlines()
        self.assertIn("CHICKEN MANDHI            3    160.00     480.00", lines)
        self.assertIn("MINT LIME                 1     35.50      35.50", lines)

    def test_shop_footer_replaces_the_thank_you(self):
        t = text(looked("bill_compact", footer="Visit us at MG Road"))
        self.assertIn("Visit us at MG Road", t)
        self.assertNotIn("Thank You", t)

    def test_no_brand_line_when_switched_off(self):
        for look in ("khamang", "classic"):
            with self.subTest(look=look):
                self.assertNotIn("MeelMate", text(looked("bill_compact", look, brand_line="")))

    def test_every_bill_fixture_fits_in_both_looks(self):
        for name in BILL_FIXTURES:
            for look in ("khamang", "classic"):
                for cols in (COLS_58, COLS_80):
                    with self.subTest(name=name, look=look, cols=cols):
                        doc = build_job(looked(name, look), cols=cols)
                        assert_fits(self, doc)
                        self.assertEqual(sum(1 for op in doc.ops if op[0] == "cut"), 1)

    def test_classic_says_bill_no_and_ends_with_the_brand_line(self):
        lines = text(looked("bill_compact", "classic")).splitlines()
        self.assertTrue(any(ln.startswith("Bill No:") for ln in lines))
        self.assertNotIn("Invoice No", "\n".join(lines))
        printed = [ln for ln in lines if ln.strip() and not ln.startswith("~")]
        self.assertEqual(printed[-1].strip(), "Billing software: MeelMate")
        # an older payload (no BILL heading, no look) still says Invoice No and has no brand
        old = text(job("bill_compact"))
        self.assertIn("Invoice No:", old)
        self.assertNotIn("MeelMate", old)

    def test_unknown_look_prints_classic(self):
        self.assertEqual(text(looked("bill_compact", "fancy")),
                         text(looked("bill_compact", "classic")))

    def test_three_lines_before_every_cut(self):
        # 1.2.1: half of 1.2.0's 5 lines (~2 cm), every bill in both looks, KOT, Z, credit note
        for name in ALL:
            doc = build_job(job(name))
            for i, op in enumerate(doc.ops):
                if op[0] == "cut":
                    with self.subTest(name=name):
                        self.assertEqual(doc.ops[i - 1], ("feed", 3))
        data = render_job(job("kot_new"))
        self.assertTrue(data.endswith(b"\n" * 3 + b"\x1d\x56\x00"), data[-12:])
        self.assertFalse(data.endswith(b"\n" * 4 + b"\x1d\x56\x00"), data[-12:])


class BillRowsTests(unittest.TestCase):
    """Agent 1.2.3, receipt.md § Bill looks: Item / Qty / Rate / Amount on every bill (58 mm had
    no Rate before 1.2.5), short variant names, BILL AMOUNT, optional WAITER line."""

    def test_short_variant_name_stays_on_the_item_row(self):
        for look in ("khamang", "classic"):
            j = looked("bill_compact_table", look)
            j["payload"]["lines"][0]["name"] = "Chicken Biriyani (Q)"
            for cols in (COLS_58, COLS_80):
                with self.subTest(look=look, cols=cols):
                    lines = text(j, cols).splitlines()
                    if cols == COLS_80:
                        row = next(ln for ln in lines if ln.upper().startswith("CHICKEN BIRIYANI (Q)"))
                        self.assertFalse(lines[lines.index(row) + 1].startswith("  "))  # no wrap
                    else:  # 1.2.5: Rate leaves ~13 letters; the size stays with its word
                        row = next(ln for ln in lines if ln.upper().startswith("CHICKEN "))
                        self.assertEqual(lines[lines.index(row) + 1].upper(), "  BIRIYANI (Q)")
                    self.assertTrue(row.endswith("480" if look == "khamang" else "480.00"))

    def test_58mm_has_a_rate_column_and_keeps_a_gap(self):
        # 1.2.5 (user's choice 2026-10-31): Rate on 58 mm too, the name takes what is left
        j = looked("bill_compact_table", "classic")
        j["payload"]["lines"][0].update(quantity="12", amount="12480.00")
        doc = build_job(j)
        assert_fits(self, doc)
        lines = to_text(doc).splitlines()
        self.assertIn("Item        Qty    Rate   Amount", lines)
        self.assertIn("Chicken      12  160.00 12480.00", lines)
        self.assertIn("  mandhi (Quarter)", lines)

    def test_waiter_line_only_when_sent(self):
        k80 = text(looked("bill_compact_table", waiter_name="Ravi"), COLS_80).splitlines()
        i = k80.index("BILL NO   2627-0001           TABLE  T4")
        self.assertEqual(k80[i + 1:i + 3], ["WAITER    Ravi", "DATE      24-10-2026 11:40 PM"])
        data = render_job(looked("bill_compact_table", waiter_name="Ravi"), cols=COLS_80)
        self.assertIn(b"WAITER    \x1b\x45\x01Ravi\x1b\x45\x00\n", data)  # value bold
        classic = text(looked("bill_compact_table", "classic", waiter_name="Ravi")).splitlines()
        i = classic.index("Table: T4    24-10-2026 11:40 PM")
        self.assertEqual(classic[i + 1], "Waiter: Ravi")
        for look in ("khamang", "classic"):
            for payload in ({"waiter_name": ""}, {"waiter_name": None}, {}):
                with self.subTest(look=look, payload=payload):
                    t = text(looked("bill_compact_table", look, **payload))
                    self.assertNotIn("WAITER", t.upper())
        long_name = looked("bill_compact_table", waiter_name="Muhammed Abdul Rahman Kunjumon")
        for cols in (COLS_58, COLS_80):
            assert_fits(self, build_job(long_name, cols=cols))


class ExpenseVoucherTests(unittest.TestCase):
    """1.2.8: expense / salary voucher (expenses.md § Voucher)."""

    def test_expense_voucher(self):
        for cols in (COLS_58, COLS_80):
            with self.subTest(cols=cols):
                t = text(job("expense_voucher"), cols=cols)
                flat = t.replace(" ", "")
                self.assertIn("MazakArabicRestaurant", flat)
                self.assertIn("EXPENSEVOUCHER", flat)
                self.assertIn("V-0007", t)
                self.assertIn("RahimChickenCentre", flat)
                self.assertEqual(total_amount(t.splitlines(), "AMOUNT"), "1200.00")
                self.assertIn("Received:", t)
                self.assertNotIn("COPY", t)
                self.assertNotIn("CANCELLED", t)
                self.assertNotIn("Unknown job kind", t)

    def test_salary_voucher_copy(self):
        t = text(job("expense_voucher_salary"))
        flat = t.replace(" ", "")
        self.assertIn("SALARYVOUCHER", flat)
        self.assertIn("COPY", t)
        self.assertIn("AnwarSadath", flat)
        self.assertIn("Nov2026", flat)
        self.assertEqual(flat.count("AdvanceforNovember"), 1)  # note printed once
        self.assertEqual(total_amount(t.splitlines(), "AMOUNT"), "5000.00")

    def test_cancelled_voucher(self):
        t = text(job("expense_voucher_cancelled"))
        self.assertIn("CANCELLED", t)
        self.assertIn("Typed1200insteadof120", t.replace(" ", "").replace("\n", ""))

    def test_voucher_without_rows_uses_named_fields(self):
        j = job("expense_voucher")
        j["payload"].pop("rows")
        j["payload"].pop("footer")
        t = text(j)
        self.assertIn("V-0007", t)
        self.assertIn("Paid by:", t)
        self.assertIn("Given by: Cashier", t)

    def test_unknown_kind_name_with_voucher_payload(self):
        j = job("expense_voucher")
        j["kind"] = "voucher_v2"
        self.assertIn("V-0007", text(j))


class SalesStatementTests(unittest.TestCase):
    """1.3.0: Reports › Print on bill printer (reporting.md)."""

    def test_statement_on_58_and_80(self):
        for cols in (COLS_58, COLS_80):
            with self.subTest(cols=cols):
                t = text(job("sales_statement"), cols=cols)
                flat = t.replace(" ", "").replace("\n", "")
                for want in ("MazakArabicRestaurant", "SALESSTATEMENT", "FromSun,1Nov2026", "SALES",
                             "MONEYRECEIVED", "ITEMSSOLD", "Rs.1,84,560.00", "120x", "Rs.24,000.00",
                             "Itemamountsarebeforediscounts", "PrintedfromMeelMate"):
                    self.assertIn(want, flat)
                self.assertNotIn("Unknown job kind", t)

    def test_no_items(self):
        j = job("sales_statement")
        j["payload"]["items"] = []
        self.assertIn("No closed bills", text(j))

    def test_kind_from_doc_when_kind_unknown(self):
        j = job("sales_statement")
        j["kind"] = "statement_v2"
        self.assertIn("SALES", text(j))
