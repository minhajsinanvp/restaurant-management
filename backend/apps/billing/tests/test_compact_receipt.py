"""Compact bill for quick-bill orders — docs/v2/types/receipt.md § Compact bill.

A quick-sale order (``Order.is_quick_bill``) gets ``layout: "compact"`` and no amount in
words, no intra-state place of supply, no "Prices are inclusive of GST" legend and no default
footer. Every other bill keeps the full layout.
"""
from __future__ import annotations

import uuid
from decimal import Decimal

from django.test import TestCase

from apps.billing.models import Invoice
from apps.billing.receipt import DEFAULT_FOOTER, INCLUSIVE_LEGEND, build_receipt
from apps.core import gst
from apps.orders.models import Order
from apps.orders.services import add_order_line, create_invoice_from_order, create_order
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

    def test_ticket_bill_keeps_the_full_layout(self):
        order = create_order(tenant=self.tenant, table_label="T4")
        self.assertFalse(order.is_quick_bill)
        add_order_line(tenant=self.tenant, order=order, menu_item=self.tea, quantity=D("2"))
        order = create_invoice_from_order(tenant=self.tenant, order=order)
        r = build_receipt(tenant=self.tenant, invoice=order.invoice)
        self.assertEqual(r["layout"], "full")
        self.assertTrue(r["amount_in_words"].startswith("Rupees"))
        self.assertEqual(r["place_of_supply"]["state_code"], "32")
        self.assertEqual(r["legend"], INCLUSIVE_LEGEND)
        self.assertEqual(r["footer"], DEFAULT_FOOTER)
