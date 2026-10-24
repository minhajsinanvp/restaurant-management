"""Compact bill — docs/v2/types/receipt.md § Compact bill.

Every bill (quick bill, table and ticket bills) gets ``layout: "compact"`` and no amount in
words, no intra-state place of supply, no "Prices are inclusive of GST" legend and no default
footer. ``at_table`` is true only for an order at a table (compact prints "Table: T4").
"""
from __future__ import annotations

import uuid
from decimal import Decimal

from django.test import TestCase

from apps.billing.models import Invoice
from apps.billing.receipt import build_receipt
from apps.core import gst
from apps.orders.models import Order
from apps.orders.services import add_order_line, create_invoice_from_order, create_order
from apps.tables.services import create_table
from apps.orders.tests.test_quick_sale import KL_GSTIN, QuickSaleFixture
from apps.printjobs.models import PrintJob

D = Decimal


class CompactReceiptTests(QuickSaleFixture, TestCase):
    slug = "qbcompact"

    def setUp(self):
        super().setUp()
        self.set_flags(
            gstin=KL_GSTIN, state_code="32", prices_include_tax=True,
            fssai_license="11322999000123",
        )

    def paid_receipt(self, **body) -> dict:
        inv = self.sale("pay", **body).data["data"]["invoice"]
        invoice = Invoice.objects.for_tenant(self.tenant).get(pk=inv["id"])
        return build_receipt(tenant=self.tenant, invoice=invoice)

    def test_quick_bill_is_compact(self):
        r = self.paid_receipt()
        self.assertTrue(Order.objects.for_tenant(self.tenant).get().is_quick_bill)
        self.assertEqual(r["layout"], "compact")
        self.assertEqual(r["document_title"], "TAX INVOICE")
        self.assertEqual(r["amount_in_words"], "")
        self.assertIsNone(r["place_of_supply"])  # intra-state B2C
        self.assertIs(r["inter_state"], False)
        self.assertEqual(r["legend"], "")
        self.assertEqual(r["footer"], "")
        # Legal lines stay: GSTIN, FSSAI, the GST rows.
        self.assertEqual(r["supplier"]["gstin"], KL_GSTIN)
        self.assertEqual(r["supplier"]["fssai_license"], "11322999000123")
        self.assertEqual(r["fssai_line"], "FSSAI Lic. No. 11322999000123")
        self.assertTrue(r["tax_summary"])
        self.assertIs(r["reverse_charge"], False)  # key kept; compact renderers skip it
        self.assertIs(r["at_table"], False)

    def test_shop_message_still_prints(self):
        self.set_flags(bill_footer="Visit again")
        self.assertEqual(self.paid_receipt()["footer"], "Visit again")

    def test_pre_bill_job_is_compact(self):
        self.sale("bill", client_uuid=str(uuid.uuid4()))
        (job,) = self.jobs(PrintJob.Kind.BILL)
        self.assertEqual(job.payload["layout"], "compact")
        self.assertIs(job.payload["is_provisional"], True)
        self.assertEqual(job.payload["amount_in_words"], "")

    def test_composition_legend_is_never_dropped(self):
        self.set_flags(tax_regime="composition")
        r = self.paid_receipt()
        self.assertEqual(r["layout"], "compact")
        self.assertEqual(r["legend"], gst.COMPOSITION_LEGEND)

    def ticket_receipt(self, **order_kwargs) -> dict:
        order = create_order(tenant=self.tenant, **order_kwargs)
        self.assertFalse(order.is_quick_bill)
        add_order_line(tenant=self.tenant, order=order, menu_item=self.tea, quantity=D("2"))
        order = create_invoice_from_order(tenant=self.tenant, order=order)
        return build_receipt(tenant=self.tenant, invoice=order.invoice)

    def test_table_bill_is_compact_with_its_table(self):
        table = create_table(tenant=self.tenant, code="cb4", name="CB4", capacity=4)
        r = self.ticket_receipt(table=table)
        self.assertEqual(r["layout"], "compact")
        self.assertEqual((r["table_label"], r["at_table"]), ("cb4", True))
        self.assertEqual(r["document_title"], "PRE-BILL (NOT A TAX INVOICE)")
        self.assertEqual(r["amount_in_words"], "")
        self.assertIsNone(r["place_of_supply"])
        self.assertEqual(r["legend"], "")
        self.assertEqual(r["footer"], "")

    def test_ticket_takeaway_is_compact_without_a_table_row(self):
        r = self.ticket_receipt(table_label="Parcel · Ali")
        self.assertEqual(r["layout"], "compact")
        self.assertIs(r["at_table"], False)
