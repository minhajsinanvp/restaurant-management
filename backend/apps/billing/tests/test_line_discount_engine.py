"""Item adjustments in the tax engine + pure helpers — docs/v2/types/line-discounts.md."""
from __future__ import annotations

import random
from decimal import ROUND_HALF_UP, Decimal

from django.test import SimpleTestCase

from apps.billing.line_discounts import (
    LineDiscountError,
    approval_action,
    clean_line_discount,
    line_discount_amount,
)
from apps.billing.tax_engine import LineInput, allocate, compute_bill, money, round_to_rupee
from apps.core.approvals import Approval

D = Decimal
ZERO = D("0.00")


def legacy_compute_bill(*, lines, discount_amount, service_charge_amount, inter_state=False,
                        collect_tax=True, gst=True, round_total=True):
    """Frozen copy of ``compute_bill`` before line-discounts (commit 80f484a), returning the
    tuple of every value it produced. Bills without item adjustments must match it exactly."""
    subtotals = [money(ln.subtotal) for ln in lines]
    subtotal = money(sum(subtotals, D("0")))
    discount_amount = min(money(discount_amount), subtotal) if subtotal > 0 else ZERO
    service_charge_amount = money(service_charge_amount) if subtotal > 0 else ZERO
    disc_shares = allocate(discount_amount, subtotals)
    after_disc = [s - d for s, d in zip(subtotals, disc_shares)]
    svc_shares = allocate(service_charge_amount, after_disc)
    service_charge_amount = money(sum(svc_shares, D("0")))
    out = []
    for ln, sub, d, s in zip(lines, subtotals, disc_shares, svc_shares):
        taxable = money(sub - d + s)
        rate = D(ln.rate or 0)
        cg = sg = ig = ot = ZERO
        cgr = sgr = igr = ZERO
        if collect_tax and rate > 0:
            if not gst:
                ot = money(taxable * rate / 100)
            elif inter_state:
                igr, ig = rate, money(taxable * rate / 100)
            else:
                cgr = sgr = rate / 2
                cg = money(taxable * (rate / 2) / 100)
                sg = cg
        out.append((sub, rate, d, s, taxable, cgr, sgr, igr, cg, sg, ig, ot))
    taxable_total = money(sum((x[4] for x in out), D("0")))
    tax = money(sum((x[8] + x[9] + x[10] + x[11] for x in out), D("0")))
    exact = money(taxable_total + tax)
    total = round_to_rupee(exact) if round_total else exact
    return (tuple(out), subtotal, discount_amount, service_charge_amount, taxable_total, tax,
            exact, total, money(total - exact))


def as_tuple(bill):
    lines = tuple(
        (x.subtotal, x.rate, x.discount_share, x.service_share, x.taxable_value, x.cgst_rate,
         x.sgst_rate, x.igst_rate, x.cgst_amount, x.sgst_amount, x.igst_amount, x.other_tax)
        for x in bill.lines
    )
    return (lines, bill.subtotal, bill.discount_amount, bill.service_charge_amount,
            bill.taxable_value, bill.tax_amount, bill.exact_total, bill.total, bill.round_off)


class NoAdjustmentIsUnchangedTests(SimpleTestCase):
    def test_fuzzed_bills_match_the_pre_slice_engine_exactly(self):
        rng = random.Random(20261017)
        for case in range(600):
            n = rng.randint(1, 6)
            lines = [
                LineInput(
                    D(rng.randint(0, 250000)) / 100,
                    rng.choice([D("0"), D("5"), D("12"), D("18"), D("28"), D("5.00")]),
                )
                for _ in range(n)
            ]
            kwargs = dict(
                discount_amount=D(rng.randint(0, 300000)) / 100 if rng.random() < 0.6 else D("0"),
                service_charge_amount=D(rng.randint(0, 50000)) / 100 if rng.random() < 0.5 else D("0"),
                inter_state=rng.random() < 0.3,
                collect_tax=rng.random() < 0.85,
                gst=rng.random() < 0.85,
            )
            kwargs["round_total"] = kwargs["gst"]
            with self.subTest(case=case):
                new = as_tuple(compute_bill(lines=lines, **kwargs))
                self.assertEqual(new, legacy_compute_bill(lines=lines, **kwargs))
                # An explicit zero adjustment is the same as none
                zeroed = [LineInput(ln.subtotal, ln.rate, D("0")) for ln in lines]
                self.assertEqual(as_tuple(compute_bill(lines=zeroed, **kwargs)), new)
                # packing-charge.md: a bill without packing (packing_applied = false → every
                # line packing 0) is byte-for-byte the pre-slice engine too
                no_packing = [LineInput(ln.subtotal, ln.rate, D("0"), D("0.00")) for ln in lines]
                bill = compute_bill(lines=no_packing, **kwargs)
                self.assertEqual(as_tuple(bill), new)
                self.assertEqual(bill.packing_charge_amount, ZERO)
                # Decimal exponent too (byte-for-byte when stored / serialised)
                for a, b in zip(new[0], legacy_compute_bill(lines=lines, **kwargs)[0]):
                    self.assertEqual([str(v) for v in a], [str(v) for v in b])


class LineAdjustmentMathTests(SimpleTestCase):
    def test_percent_line_discount_reduces_taxable(self):
        bill = compute_bill(
            lines=[LineInput(D("200.00"), D("5"), D("20.00")), LineInput(D("100.00"), D("5"))],
            discount_amount=D("0"),
            service_charge_amount=D("0"),
        )
        a, b = bill.lines
        self.assertEqual((a.line_discount, a.net, a.taxable_value), (D("20.00"), D("180.00"), D("180.00")))
        self.assertEqual((a.cgst_amount, a.sgst_amount), (D("4.50"), D("4.50")))
        self.assertEqual(b.taxable_value, D("100.00"))
        self.assertEqual(bill.subtotal, D("300.00"))  # gross
        self.assertEqual(bill.line_discount_amount, D("20.00"))
        self.assertEqual(bill.tax_amount, D("14.00"))
        self.assertEqual(bill.total, D("294.00"))

    def test_nc_line_has_no_taxable_value_and_no_gst(self):
        bill = compute_bill(
            lines=[LineInput(D("250.00"), D("5"), D("250.00")), LineInput(D("100.00"), D("18"))],
            discount_amount=D("0"),
            service_charge_amount=D("0"),
        )
        nc, other = bill.lines
        self.assertEqual((nc.taxable_value, nc.tax, nc.total), (ZERO, ZERO, ZERO))
        self.assertEqual(other.taxable_value, D("100.00"))
        self.assertEqual(bill.tax_amount, D("18.00"))
        self.assertEqual(bill.total, D("118.00"))

    def test_bill_discount_allocated_on_nets_not_gross(self):
        bill = compute_bill(
            lines=[LineInput(D("200.00"), D("5"), D("50.00")), LineInput(D("100.00"), D("5"))],
            discount_amount=D("25.00"),  # 10 % of nets 250
            service_charge_amount=D("0"),
        )
        a, b = bill.lines
        # nets 150 / 100 → 15 / 10 (on gross it would be 16.67 / 8.33)
        self.assertEqual((a.discount_share, b.discount_share), (D("15.00"), D("10.00")))
        self.assertEqual((a.taxable_value, b.taxable_value), (D("135.00"), D("90.00")))
        self.assertEqual(bill.taxable_value, bill.subtotal - bill.line_discount_amount - bill.discount_amount)

    def test_fixed_bill_discount_capped_at_nets(self):
        bill = compute_bill(
            lines=[LineInput(D("100.00"), D("5"), D("100.00")), LineInput(D("100.00"), D("5"), D("60.00"))],
            discount_amount=D("500.00"),
            service_charge_amount=D("0"),
        )
        self.assertEqual(bill.discount_amount, D("40.00"))
        self.assertEqual(bill.taxable_value, ZERO)
        self.assertEqual((bill.total, bill.round_off), (ZERO, ZERO))

    def test_service_charge_skips_nc_lines_and_vanishes_on_all_nc(self):
        bill = compute_bill(
            lines=[LineInput(D("100.00"), D("5"), D("100.00")), LineInput(D("200.00"), D("5"))],
            discount_amount=D("0"),
            service_charge_amount=D("20.00"),
        )
        nc, paid = bill.lines
        self.assertEqual((nc.service_share, nc.taxable_value), (ZERO, ZERO))
        self.assertEqual((paid.service_share, paid.taxable_value), (D("20.00"), D("220.00")))
        all_nc = compute_bill(
            lines=[LineInput(D("100.00"), D("5"), D("100.00"))],
            discount_amount=D("10.00"),
            service_charge_amount=D("10.00"),
        )
        self.assertEqual((all_nc.discount_amount, all_nc.service_charge_amount), (ZERO, ZERO))
        self.assertEqual((all_nc.total, all_nc.round_off, all_nc.tax_amount), (ZERO, ZERO, ZERO))
        self.assertEqual(all_nc.subtotal, D("100.00"))

    def test_rounding_and_reconciliation(self):
        # 3 × 33.33 = 99.99; 12.5 % → 12.49875 → 12.50 (ROUND_HALF_UP)
        amt = line_discount_amount("percent", D("12.5"), D("99.99"))
        self.assertEqual(amt, D("12.50"))
        bill = compute_bill(
            lines=[LineInput(D("99.99"), D("5"), amt), LineInput(D("33.33"), D("12"))],
            discount_amount=D("7.77"),
            service_charge_amount=D("3.33"),
        )
        self.assertEqual(sum(x.discount_share for x in bill.lines), bill.discount_amount)
        self.assertEqual(sum(x.service_share for x in bill.lines), bill.service_charge_amount)
        self.assertEqual(
            bill.taxable_value,
            bill.subtotal - bill.line_discount_amount - bill.discount_amount + bill.service_charge_amount,
        )
        self.assertEqual(bill.tax_amount, sum(x.tax for x in bill.lines))
        self.assertEqual(bill.total, bill.exact_total.quantize(D("1"), rounding=ROUND_HALF_UP))

    def test_inter_state_igst_on_net(self):
        bill = compute_bill(
            lines=[LineInput(D("200.00"), D("5"), D("20.00"))],
            discount_amount=D("0"),
            service_charge_amount=D("0"),
            inter_state=True,
        )
        ln = bill.lines[0]
        self.assertEqual((ln.cgst_amount, ln.igst_rate, ln.igst_amount), (ZERO, D("5"), D("9.00")))
        self.assertEqual(bill.total, D("189.00"))

    def test_composition_collects_no_tax_on_nets(self):
        bill = compute_bill(
            lines=[LineInput(D("199.50"), D("5"), D("19.95")), LineInput(D("50.00"), D("5"), D("50.00"))],
            discount_amount=D("0"),
            service_charge_amount=D("0"),
            collect_tax=False,
        )
        self.assertEqual(bill.tax_amount, ZERO)
        self.assertEqual(bill.taxable_value, D("179.55"))
        self.assertEqual((bill.total, bill.round_off), (D("180.00"), D("0.45")))

    def test_adjustment_is_clamped_to_the_line(self):
        bill = compute_bill(
            lines=[LineInput(D("50.00"), D("5"), D("80.00")), LineInput(D("50.00"), D("5"), D("-5"))],
            discount_amount=D("0"),
            service_charge_amount=D("0"),
        )
        self.assertEqual([x.line_discount for x in bill.lines], [D("50.00"), ZERO])
        self.assertEqual(bill.taxable_value, D("50.00"))


class HelperTests(SimpleTestCase):
    def test_amounts(self):
        self.assertEqual(line_discount_amount("percent", D("10"), D("220.00")), D("22.00"))
        self.assertEqual(line_discount_amount("fixed", D("500"), D("220.00")), D("220.00"))
        self.assertEqual(line_discount_amount("fixed", D("25"), D("220.00")), D("25.00"))
        self.assertEqual(line_discount_amount("nc", D("100"), D("220.00")), D("220.00"))
        self.assertEqual(line_discount_amount("none", D("50"), D("220.00")), ZERO)
        self.assertEqual(line_discount_amount("percent", D("10"), D("0")), ZERO)

    def test_clean_normalises_and_validates(self):
        self.assertEqual(clean_line_discount("none", "50", "x"), ("none", ZERO, ""))
        self.assertEqual(clean_line_discount("nc", "7", "  Staff meal "), ("nc", D("100"), "Staff meal"))
        self.assertEqual(clean_line_discount("percent", "12.5", "Regular"), ("percent", D("12.50"), "Regular"))
        self.assertEqual(clean_line_discount("fixed", 40, "Regular"), ("fixed", D("40.00"), "Regular"))
        bad = [
            (("bogus", "1", "Reason"), "discount_type"),
            ((None, "1", "Reason"), "discount_type"),
            (("percent", "0", "Reason"), "discount_value"),
            (("percent", "100.01", "Reason"), "discount_value"),
            (("percent", None, "Reason"), "discount_value"),
            (("fixed", "-5", "Reason"), "discount_value"),
            (("fixed", "0", "Reason"), "discount_value"),
            (("fixed", "abc", "Reason"), "discount_value"),
            (("fixed", "NaN", "Reason"), "discount_value"),
            (("fixed", "1.005", "Reason"), "discount_value"),
            (("percent", "10", "ab"), "reason"),
            (("nc", None, ""), "reason"),
        ]
        for args, field in bad:
            with self.subTest(args=args):
                with self.assertRaises(LineDiscountError) as ctx:
                    clean_line_discount(*args)
                self.assertEqual(ctx.exception.field, field)

    def test_approval_rule(self):
        cases = [
            (("none", "0", "percent", "10"), Approval.DISCOUNT),
            (("none", "0", "nc", "100"), Approval.NO_CHARGE),
            (("percent", "10", "percent", "15"), Approval.DISCOUNT),
            (("percent", "10", "percent", "5"), None),
            (("percent", "10", "percent", "10"), None),
            (("percent", "10", "fixed", "10"), Approval.DISCOUNT),
            (("fixed", "50", "percent", "5"), Approval.DISCOUNT),
            (("percent", "10", "nc", "100"), Approval.NO_CHARGE),
            (("nc", "100", "percent", "10"), Approval.DISCOUNT),
            (("nc", "100", "nc", "100"), None),
            (("nc", "100", "none", "0"), None),
            (("fixed", "50", "none", "0"), None),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                self.assertEqual(approval_action(*args), expected)

