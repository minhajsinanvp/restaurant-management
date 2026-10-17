"""Packing charge in the tax engine + pure helpers — docs/v2/types/packing-charge.md.

Per line ``taxable_value = net − bill-discount share + service share + packing``: neither
discount reduces packing, the service charge is not computed on it, and it is taxed at the
line's own rate. Bills without packing are pinned to the pre-slice engine by the fuzz test
in ``test_line_discount_engine.py``.
"""
from __future__ import annotations

import random
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace

from django.test import SimpleTestCase

from apps.billing.packing import line_packing_amount, packing_applies
from apps.billing.tax_engine import LineInput, compute_bill

D = Decimal
ZERO = D("0.00")


class PackingMathTests(SimpleTestCase):
    def test_packing_is_added_to_the_line_taxable_and_taxed_at_its_rate(self):
        bill = compute_bill(
            lines=[LineInput(D("220.00"), D("5"), packing=D("10.00")), LineInput(D("100.00"), D("18"))],
            discount_amount=D("0"),
            service_charge_amount=D("0"),
        )
        biryani, soda = bill.lines
        self.assertEqual((biryani.packing, biryani.taxable_value), (D("10.00"), D("230.00")))
        self.assertEqual((biryani.cgst_amount, biryani.sgst_amount), (D("5.75"), D("5.75")))
        self.assertEqual((soda.packing, soda.taxable_value), (ZERO, D("100.00")))
        self.assertEqual(bill.subtotal, D("320.00"))  # gross food only
        self.assertEqual(bill.packing_charge_amount, D("10.00"))
        self.assertEqual(bill.taxable_value, D("330.00"))
        self.assertEqual(bill.tax_amount, D("29.50"))
        self.assertEqual((bill.exact_total, bill.total, bill.round_off), (D("359.50"), D("360.00"), D("0.50")))

    def test_bill_discount_is_not_applied_to_packing(self):
        lines = [LineInput(D("200.00"), D("5")), LineInput(D("100.00"), D("5"))]
        packed = [LineInput(D("200.00"), D("5"), packing=D("10.00")), LineInput(D("100.00"), D("5"), packing=D("5.00"))]
        plain = compute_bill(lines=lines, discount_amount=D("30.00"), service_charge_amount=D("0"))
        bill = compute_bill(lines=packed, discount_amount=D("30.00"), service_charge_amount=D("0"))
        self.assertEqual(bill.discount_amount, D("30.00"))  # 10 % of food nets, not of food + packing
        self.assertEqual([x.discount_share for x in bill.lines], [x.discount_share for x in plain.lines])
        self.assertEqual([x.taxable_value for x in bill.lines], [D("190.00"), D("95.00")])

    def test_fixed_bill_discount_cap_ignores_packing(self):
        bill = compute_bill(
            lines=[LineInput(D("100.00"), D("5"), packing=D("10.00"))],
            discount_amount=D("500.00"),
            service_charge_amount=D("0"),
        )
        self.assertEqual(bill.discount_amount, D("100.00"))  # capped at the food, packing stays
        self.assertEqual(bill.taxable_value, D("10.00"))
        self.assertEqual(bill.tax_amount, D("0.50"))

    def test_item_discount_never_reduces_packing(self):
        bill = compute_bill(
            lines=[LineInput(D("220.00"), D("5"), D("22.00"), D("10.00"))],
            discount_amount=D("0"),
            service_charge_amount=D("0"),
        )
        ln = bill.lines[0]
        self.assertEqual((ln.line_discount, ln.net, ln.packing), (D("22.00"), D("198.00"), D("10.00")))
        self.assertEqual(ln.taxable_value, D("208.00"))

    def test_service_charge_base_excludes_packing(self):
        lines = [LineInput(D("200.00"), D("5")), LineInput(D("100.00"), D("5"))]
        packed = [LineInput(D("200.00"), D("5"), packing=D("10.00")), LineInput(D("100.00"), D("5"))]
        plain = compute_bill(lines=lines, discount_amount=D("0"), service_charge_amount=D("30.00"))
        bill = compute_bill(lines=packed, discount_amount=D("0"), service_charge_amount=D("30.00"))
        self.assertEqual(bill.service_charge_amount, D("30.00"))
        self.assertEqual([x.service_share for x in bill.lines], [x.service_share for x in plain.lines])
        self.assertEqual([x.taxable_value for x in bill.lines], [D("230.00"), D("110.00")])

    def test_packing_survives_a_100_percent_food_discount(self):
        # All food off (bill discount = nets) → no service base; packing is still charged.
        bill = compute_bill(
            lines=[LineInput(D("100.00"), D("5"), packing=D("10.00"))],
            discount_amount=D("100.00"),
            service_charge_amount=D("10.00"),
        )
        self.assertEqual((bill.discount_amount, bill.service_charge_amount), (D("100.00"), ZERO))
        self.assertEqual((bill.taxable_value, bill.tax_amount, bill.total), (D("10.00"), D("0.50"), D("11.00")))

    def test_inter_state_igst_on_packing(self):
        bill = compute_bill(
            lines=[LineInput(D("200.00"), D("5"), packing=D("10.00"))],
            discount_amount=D("0"),
            service_charge_amount=D("0"),
            inter_state=True,
        )
        ln = bill.lines[0]
        self.assertEqual((ln.cgst_amount, ln.igst_rate, ln.igst_amount), (ZERO, D("5"), D("10.50")))
        self.assertEqual(bill.total, D("221.00"))  # 220.50 rounded

    def test_composition_collects_no_tax_on_packing(self):
        bill = compute_bill(
            lines=[LineInput(D("199.50"), D("5"), packing=D("5.00"))],
            discount_amount=D("0"),
            service_charge_amount=D("0"),
            collect_tax=False,
        )
        self.assertEqual(bill.tax_amount, ZERO)
        self.assertEqual(bill.taxable_value, D("204.50"))
        self.assertEqual((bill.total, bill.round_off), (D("205.00"), D("0.50")))

    def test_non_gst_currency_taxes_packing_without_rounding(self):
        bill = compute_bill(
            lines=[LineInput(D("10.00"), D("10"), packing=D("0.55"))],
            discount_amount=D("0"),
            service_charge_amount=D("0"),
            gst=False,
            round_total=False,
        )
        self.assertEqual(bill.lines[0].other_tax, D("1.06"))  # 10 % of 10.55 = 1.055 → 1.06
        self.assertEqual((bill.total, bill.round_off), (D("11.61"), ZERO))

    def test_negative_packing_is_clamped(self):
        bill = compute_bill(
            lines=[LineInput(D("50.00"), D("5"), packing=D("-5"))],
            discount_amount=D("0"),
            service_charge_amount=D("0"),
        )
        self.assertEqual((bill.lines[0].packing, bill.packing_charge_amount), (ZERO, ZERO))
        self.assertEqual(bill.taxable_value, D("50.00"))

    def test_fuzzed_packing_leaves_shares_alone_and_reconciles(self):
        rng = random.Random(20261017)
        for case in range(400):
            n = rng.randint(1, 6)
            subs = [D(rng.randint(0, 250000)) / 100 for _ in range(n)]
            rates = [rng.choice([D("0"), D("5"), D("12"), D("18")]) for _ in range(n)]
            discs = [min(D(rng.randint(0, 30000)) / 100, s) if rng.random() < 0.3 else ZERO for s in subs]
            packs = [D(rng.randint(0, 3000)) / 100 if rng.random() < 0.6 else ZERO for _ in range(n)]
            kwargs = dict(
                discount_amount=D(rng.randint(0, 300000)) / 100 if rng.random() < 0.6 else D("0"),
                service_charge_amount=D(rng.randint(0, 50000)) / 100 if rng.random() < 0.5 else D("0"),
                inter_state=rng.random() < 0.3,
                collect_tax=rng.random() < 0.85,
            )
            with self.subTest(case=case):
                plain = compute_bill(
                    lines=[LineInput(s, r, d) for s, r, d in zip(subs, rates, discs)], **kwargs
                )
                bill = compute_bill(
                    lines=[LineInput(s, r, d, p) for s, r, d, p in zip(subs, rates, discs, packs)], **kwargs
                )
                self.assertEqual(bill.discount_amount, plain.discount_amount)
                self.assertEqual(bill.service_charge_amount, plain.service_charge_amount)
                for a, b, p in zip(bill.lines, plain.lines, packs):
                    self.assertEqual((a.discount_share, a.service_share), (b.discount_share, b.service_share))
                    self.assertEqual(a.taxable_value, b.taxable_value + p)
                self.assertEqual(bill.packing_charge_amount, sum(packs, ZERO))
                self.assertEqual(
                    bill.taxable_value,
                    bill.subtotal - bill.line_discount_amount - bill.discount_amount
                    + bill.service_charge_amount + bill.packing_charge_amount,
                )
                self.assertEqual(bill.tax_amount, sum((x.tax for x in bill.lines), ZERO))
                self.assertEqual(bill.total, bill.exact_total.quantize(D("1"), rounding=ROUND_HALF_UP))


class PackingHelperTests(SimpleTestCase):
    def test_line_packing_amount(self):
        self.assertEqual(line_packing_amount(applied=True, discount_type="none", quantity=D("2"), unit_charge=D("10")), D("20.00"))
        self.assertEqual(line_packing_amount(applied=True, discount_type="percent", quantity=D("1"), unit_charge=D("5")), D("5.00"))
        self.assertEqual(line_packing_amount(applied=True, discount_type="fixed", quantity=D("3"), unit_charge=D("3.33")), D("9.99"))
        # nc line: no packing (packing-charge.md § Complimentary)
        self.assertEqual(line_packing_amount(applied=True, discount_type="nc", quantity=D("2"), unit_charge=D("10")), ZERO)
        # bill without packing
        self.assertEqual(line_packing_amount(applied=False, discount_type="none", quantity=D("2"), unit_charge=D("10")), ZERO)
        # rounding: 1.5 × 3.33 = 4.995 → 5.00 (ROUND_HALF_UP); 0.333 × 1.50 = 0.4995 → 0.50
        self.assertEqual(line_packing_amount(applied=True, discount_type="none", quantity=D("1.5"), unit_charge=D("3.33")), D("5.00"))
        self.assertEqual(line_packing_amount(applied=True, discount_type="none", quantity=D("0.333"), unit_charge=D("1.50")), D("0.50"))
        for unit in (None, D("0"), D("-5")):
            self.assertEqual(line_packing_amount(applied=True, discount_type="none", quantity=D("1"), unit_charge=unit), ZERO)

    def test_packing_applies(self):
        on, off = SimpleNamespace(packing_charge_enabled=True), SimpleNamespace(packing_charge_enabled=False)
        self.assertTrue(packing_applies(is_parcel=True, tenant=on))
        self.assertFalse(packing_applies(is_parcel=False, tenant=on))
        self.assertFalse(packing_applies(is_parcel=True, tenant=off))
        self.assertFalse(packing_applies(is_parcel=True, tenant=object()))
