"""Bill looks (receipt.md § Bill looks, 2026-10-29): heading BILL on every bill, the shop's
look and MeelMate line in the payload, and no Scan to pay QR unless superadmin switches it on."""
from __future__ import annotations

import uuid

from django.test import TestCase

from apps.billing.models import Invoice
from apps.billing.receipt import BRAND_LINE, build_receipt
from apps.orders.tests.test_quick_sale import KL_GSTIN, QuickSaleFixture


class BillLookPayloadTests(QuickSaleFixture, TestCase):
    slug = "billlooks"

    def setUp(self):
        super().setUp()
        self.set_flags(gstin=KL_GSTIN, state_code="32", upi_vpa="looks@okaxis")

    def receipt(self, action: str) -> dict:
        res = self.sale(action, client_uuid=str(uuid.uuid4()))
        inv = Invoice.objects.for_tenant(self.tenant).get(pk=res.data["data"]["invoice"]["id"])
        return build_receipt(tenant=self.tenant, invoice=inv)

    def test_defaults_classic_brand_line_on_no_qr(self):
        open_bill = self.receipt("bill")
        self.assertTrue(open_bill["is_provisional"])
        self.assertEqual(open_bill["document_title"], "BILL")
        self.assertEqual(open_bill["bill_look"], "classic")
        self.assertEqual(open_bill["brand_line"], BRAND_LINE)
        self.assertIsNone(open_bill["upi_qr"])  # the shop has a UPI ID, the switch is off

        paid = self.receipt("pay")
        self.assertFalse(paid["is_provisional"])
        self.assertEqual(paid["document_title"], "BILL")
        self.assertEqual(paid["document_type"], "tax_invoice")  # still a tax invoice in law

    def test_superadmin_switches_reach_the_payload(self):
        self.set_flags(bill_look="khamang", bill_brand_line=False, bill_upi_qr=True)
        r = self.receipt("bill")
        self.assertEqual(r["bill_look"], "khamang")
        self.assertEqual(r["brand_line"], "")
        self.assertEqual(r["upi_qr"]["vpa"], "looks@okaxis")
        self.assertEqual(r["upi_qr"]["amount"], r["amount_due"])

    def test_composition_and_unregistered_bills_say_bill(self):
        self.set_flags(tax_regime="composition")
        self.assertEqual(self.receipt("pay")["document_title"], "BILL")
        self.set_flags(tax_regime="unregistered", gstin="")
        r = self.receipt("pay")
        self.assertEqual(r["document_title"], "BILL")
        self.assertEqual(r["document_type"], "bill_of_supply")
