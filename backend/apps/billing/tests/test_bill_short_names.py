"""Size short names and the waiter on bills (receipt.md § Bill looks › Size short names /
Waiter on bills, 2026-10-30). Bills print "QB Tea (H)"; KOTs and credit notes keep the full
size name; ``waiter_name`` only with the superadmin switch and only for a waiter."""
from __future__ import annotations

import uuid
from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.billing.models import Invoice
from apps.billing.receipt import bill_line_name, build_receipt
from apps.catalog.services import add_variant, update_variant
from apps.fiscal.receipt import build_credit_note_receipt
from apps.fiscal.services import create_credit_note
from apps.orders.models import Order
from apps.orders.tests.test_quick_sale import KL_GSTIN, QuickSaleFixture
from apps.printjobs.models import PrintJob


class BillShortNameFixture(QuickSaleFixture):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.half = add_variant(tenant=cls.tenant, item=cls.tea, name="Half", price=Decimal("8"))
        cls.quarter = add_variant(
            tenant=cls.tenant, item=cls.tea, name="Quarter", price=Decimal("5"), short_name="Qtr"
        )
        cls.glass = add_variant(tenant=cls.tenant, item=cls.tea, name="250ml", price=Decimal("10"))

    def setUp(self):
        super().setUp()
        self.set_flags(gstin=KL_GSTIN, state_code="32")

    def sized(self, *variants, puff=True) -> list[dict]:
        lines = [
            {"menu_item_id": str(self.tea.id), "variant_id": str(v.id), "quantity": "1"}
            for v in variants
        ]
        if puff:
            lines.append({"menu_item_id": str(self.puff.id), "quantity": "1"})
        return lines

    def invoice_of(self, res) -> Invoice:
        return Invoice.objects.for_tenant(self.tenant).get(pk=res.data["data"]["invoice"]["id"])

    def names(self, payload: dict) -> list[str]:
        return [ln["name"] for ln in payload["lines"]]


class BillShortNameTests(BillShortNameFixture, TestCase):
    slug = "billsname"

    def test_bill_uses_short_name_or_first_letter(self):
        res = self.sale("pay", lines=self.sized(self.half, self.quarter))
        inv = self.invoice_of(res)
        # The frozen line names are untouched (bill history, credit notes, GST records).
        self.assertCountEqual(
            inv.lines.values_list("name_snapshot", flat=True),
            ["QB Tea (Half)", "QB Tea (Quarter)", "QB Puff"],
        )
        expected = ["QB Tea (H)", "QB Tea (Qtr)", "QB Puff"]  # no size → unchanged
        self.assertCountEqual(self.names(build_receipt(tenant=self.tenant, invoice=inv)), expected)
        # The print app's BILL job and the browser receipt get the same names.
        (job,) = self.jobs(PrintJob.Kind.BILL)
        self.assertCountEqual(self.names(job.payload), expected)
        browser = self.client_for(self.owner).get(f"/api/v1/billing/invoices/{inv.id}/receipt/")
        self.assertEqual(browser.status_code, 200, browser.content)
        self.assertCountEqual(self.names(browser.data["data"]), expected)

    def test_pre_bill_job_uses_short_names(self):
        res = self.sale("bill", client_uuid=str(uuid.uuid4()), lines=self.sized(self.half))
        (job,) = self.jobs(PrintJob.Kind.BILL)
        self.assertTrue(job.payload["is_provisional"])
        self.assertCountEqual(self.names(job.payload), ["QB Tea (H)", "QB Puff"])
        self.assertEqual(res.data["data"]["invoice"]["status"], Invoice.Status.OPEN)

    def test_short_name_change_shows_on_the_next_print(self):
        inv = self.invoice_of(self.sale("pay", lines=self.sized(self.half, puff=False)))
        update_variant(tenant=self.tenant, variant=self.half, fields={"short_name": "hf"})
        self.assertEqual(self.names(build_receipt(tenant=self.tenant, invoice=inv)), ["QB Tea (hf)"])

    def test_renamed_size_or_non_letter_size_keeps_the_frozen_name(self):
        inv = self.invoice_of(self.sale("pay", lines=self.sized(self.half, self.glass, puff=False)))
        self.assertCountEqual(
            self.names(build_receipt(tenant=self.tenant, invoice=inv)),
            ["QB Tea (H)", "QB Tea (250ml)"],  # "250ml" has no first letter → as frozen
        )
        update_variant(tenant=self.tenant, variant=self.half, fields={"name": "Small"})
        self.assertCountEqual(
            self.names(build_receipt(tenant=self.tenant, invoice=inv)),
            ["QB Tea (Half)", "QB Tea (250ml)"],  # snapshot no longer ends with " (Small)"
        )
        update_variant(tenant=self.tenant, variant=self.glass, fields={"short_name": "G"})
        line = inv.lines.get(variant=self.glass)
        self.assertEqual(bill_line_name(line), "QB Tea (G)")

    def test_kot_keeps_the_full_size_name(self):
        self.set_flags(print_kot_on_send=True)
        self.sale("pay", lines=self.sized(self.half, self.quarter))
        (kot,) = self.jobs(PrintJob.Kind.KOT)
        self.assertCountEqual(
            self.names(kot.payload), ["QB Tea (Half)", "QB Tea (Quarter)", "QB Puff"]
        )
        (bill,) = self.jobs(PrintJob.Kind.BILL)
        self.assertCountEqual(self.names(bill.payload), ["QB Tea (H)", "QB Tea (Qtr)", "QB Puff"])

    def test_credit_note_keeps_the_full_size_name(self):
        inv = self.invoice_of(self.sale("pay", lines=self.sized(self.half, self.quarter)))
        note = create_credit_note(
            tenant=self.tenant, invoice=inv, mode="full", reason_code="returned",
            refund_method="none",
        )
        self.assertCountEqual(
            self.names(build_credit_note_receipt(note)),
            ["QB Tea (Half)", "QB Tea (Quarter)", "QB Puff"],
        )

    def test_no_extra_query_per_sized_line(self):
        one = self.invoice_of(self.sale("pay", lines=self.sized(self.half, puff=False)))
        three = self.invoice_of(
            self.sale("pay", lines=self.sized(self.half, self.quarter, self.glass, puff=False))
        )
        build_receipt(tenant=self.tenant, invoice=one)  # warm caches
        with CaptureQueriesContext(connection) as q_one:
            build_receipt(tenant=self.tenant, invoice=one)
        with CaptureQueriesContext(connection) as q_three:
            build_receipt(tenant=self.tenant, invoice=three)
        self.assertEqual(len(q_three), len(q_one))


class BillWaiterNameTests(BillShortNameFixture, TestCase):
    slug = "billwaiter"

    def receipt(self, user) -> dict:
        res = self.sale("pay", user=user)
        return build_receipt(tenant=self.tenant, invoice=self.invoice_of(res))

    def test_switch_off_by_default(self):
        self.assertFalse(self.tenant.bill_waiter_name)
        self.assertEqual(self.receipt(self.waiter)["waiter_name"], "")

    def test_waiter_named_when_switch_on(self):
        self.set_flags(bill_waiter_name=True)
        r = self.receipt(self.waiter)
        self.assertEqual(r["waiter_name"], "Qbwait")  # login name, capital first letter
        (job,) = self.jobs(PrintJob.Kind.BILL)
        self.assertEqual(job.payload["waiter_name"], "Qbwait")

    def test_cashier_owner_or_nobody_is_not_named(self):
        self.set_flags(bill_waiter_name=True)
        self.assertEqual(self.receipt(self.cashier)["waiter_name"], "")
        self.assertEqual(self.receipt(self.owner)["waiter_name"], "")
        res = self.sale("pay", user=self.waiter)
        Order.objects.for_tenant(self.tenant).filter(
            pk=res.data["data"]["order"]["id"]
        ).update(taken_by=None)
        self.assertEqual(
            build_receipt(tenant=self.tenant, invoice=self.invoice_of(res))["waiter_name"], ""
        )

    def test_waiter_of_another_shop_is_never_named(self):
        self.set_flags(bill_waiter_name=True)
        res = self.sale("pay", user=self.waiter)
        Order.objects.filter(pk=res.data["data"]["order"]["id"]).update(
            taken_by=self.other["waiter"]
        )
        self.assertEqual(
            build_receipt(tenant=self.tenant, invoice=self.invoice_of(res))["waiter_name"], ""
        )
