"""Parcel contact — takeaway-tokens.md § Parcel contact.

The customer's name + phone on a takeaway, so staff can call when the parcel is ready: set on
create / quick sale or later with ``POST /orders/<id>/contact/``, printed under the token on the
KOT and the bill, shown in Unpaid bills and Open orders, never written into the audit log."""
from __future__ import annotations

import uuid

from django.test import SimpleTestCase, TestCase

from apps.audit.models import AuditLog
from apps.orders.contact import PHONE_MESSAGE, clean_parcel_name, clean_parcel_phone
from apps.orders.models import Order
from apps.orders.tests.test_quick_sale import QuickSaleFixture
from apps.printjobs.models import PrintJob

UNPAID_URL = "/api/v1/billing/invoices/unpaid/"


def contact_url(order_id) -> str:
    return f"/api/v1/orders/{order_id}/contact/"


class CleanContactTests(SimpleTestCase):
    def test_phone_forms(self):
        for raw, want in (
            ("", ""),
            (None, ""),
            ("  9847012345 ", "9847012345"),
            ("+91 98470 12345", "+91 98470 12345"),
            ("0484-2345678", "0484-2345678"),
            ("98470   12345", "98470 12345"),
            ("12345", "12345"),
        ):
            self.assertEqual(clean_parcel_phone(raw), want, raw)

    def test_bad_phones(self):
        for raw in ("abc", "1234", "98470x12345", "1234567890123456", "++9198", "98--12345", "-98470"):
            with self.assertRaisesMessage(ValueError, PHONE_MESSAGE):
                clean_parcel_phone(raw)

    def test_name_is_squeezed_and_capped(self):
        self.assertEqual(clean_parcel_name("  Rahul   K "), "Rahul K")
        self.assertEqual(clean_parcel_name(None), "")
        with self.assertRaises(ValueError):
            clean_parcel_name("x" * 65)


class ParcelContactTests(QuickSaleFixture, TestCase):
    slug = "pccafe"

    def contact(self, order_id, *, user=None, expect=200, **body):
        res = self.client_for(user or self.cashier).post(contact_url(order_id), body, format="json")
        self.assertEqual(res.status_code, expect, res.content)
        return res

    # --- set on create ----------------------------------------------------------------

    def test_quick_sale_saves_contact_and_prints_it_on_kot_and_pre_bill(self):
        self.set_flags(print_kot_on_send=True)
        res = self.sale(
            "bill", client_uuid=str(uuid.uuid4()), is_parcel=True,
            parcel_name="  Rahul ", parcel_phone="98470 12345",
        )
        order = res.data["data"]["order"]
        self.assertEqual((order["parcel_name"], order["parcel_phone"]), ("Rahul", "98470 12345"))
        (kot,) = self.jobs(PrintJob.Kind.KOT)
        self.assertEqual(kot.payload["parcel_name"], "Rahul")
        self.assertEqual(kot.payload["parcel_phone"], "98470 12345")
        self.assertEqual(kot.payload["token_number"], 1)
        (bill,) = self.jobs(PrintJob.Kind.BILL)
        self.assertEqual(bill.payload["parcel_name"], "Rahul")
        self.assertEqual(bill.payload["parcel_phone"], "98470 12345")

    def test_no_contact_prints_empty_keys(self):
        self.sale("bill", client_uuid=str(uuid.uuid4()))
        (bill,) = self.jobs(PrintJob.Kind.BILL)
        self.assertEqual((bill.payload["parcel_name"], bill.payload["parcel_phone"]), ("", ""))

    def test_quick_sale_bad_phone_saves_nothing(self):
        res = self.sale("pay", parcel_phone="12ab", expect=400)
        self.assertIn("parcel_phone", res.data["error"]["details"])
        self.assert_nothing_saved()

    def test_post_orders_takes_contact(self):
        res = self.client_for(self.cashier).post(
            "/api/v1/orders/",
            {"table_label": "Parcel", "parcel_name": "Anu", "parcel_phone": "+91 90000 11111"},
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        order = Order.objects.get(pk=res.data["data"]["id"])
        self.assertEqual((order.parcel_name, order.parcel_phone), ("Anu", "+91 90000 11111"))

    def test_replay_does_not_change_contact(self):
        key = str(uuid.uuid4())
        self.sale("hold", client_uuid=key, parcel_name="First")
        res = self.sale("hold", client_uuid=key, parcel_name="Second", expect=200)
        self.assertEqual(res.data["data"]["order"]["parcel_name"], "First")

    # --- contact endpoint ---------------------------------------------------------------

    def test_set_and_clear_on_an_open_order_is_audited_without_values(self):
        order_id = self.sale("hold").data["data"]["order"]["id"]
        res = self.contact(order_id, parcel_name="Rahul", parcel_phone="9847012345")
        self.assertEqual(res.data["data"]["parcel_phone"], "9847012345")
        # Same values again: no second audit row.
        self.contact(order_id, parcel_name="Rahul", parcel_phone="9847012345")
        self.contact(order_id, parcel_name="", parcel_phone="")
        rows = list(
            AuditLog.objects.filter(tenant=self.tenant, action="order.contact.update").order_by("created_at")
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].payload, {"number": rows[0].payload["number"], "has_name": True, "has_phone": True})
        self.assertEqual((rows[1].payload["has_name"], rows[1].payload["has_phone"]), (False, False))
        for row in rows:
            self.assertNotIn("9847012345", str(row.payload))
            self.assertNotIn("Rahul", str(row.payload))
        order = Order.objects.get(pk=order_id)
        self.assertEqual((order.parcel_name, order.parcel_phone), ("", ""))

    def test_waiter_can_set_it(self):
        order_id = self.sale("hold").data["data"]["order"]["id"]
        self.contact(order_id, user=self.waiter, parcel_phone="9847012345")

    def test_pay_later_bill_takes_contact_and_unpaid_list_shows_it(self):
        order_id = self.sale("bill", client_uuid=str(uuid.uuid4())).data["data"]["order"]["id"]
        self.contact(order_id, parcel_name="Rahul", parcel_phone="98470 12345")
        res = self.client_for(self.cashier).get(UNPAID_URL)
        self.assertEqual(res.status_code, 200, res.content)
        (row,) = res.data["data"]
        self.assertEqual((row["parcel_name"], row["parcel_phone"]), ("Rahul", "98470 12345"))

    def test_paid_order_is_409(self):
        order_id = self.sale("pay").data["data"]["order"]["id"]
        res = self.contact(order_id, parcel_name="Late", expect=409)
        self.assertEqual(res.data["error"]["code"], "order_closed")

    def test_bad_phone_is_400(self):
        order_id = self.sale("hold").data["data"]["order"]["id"]
        res = self.contact(order_id, parcel_phone="12", expect=400)
        self.assertEqual(res.data["error"]["details"]["parcel_phone"], [PHONE_MESSAGE])

    def test_other_shop_order_is_404(self):
        other_order = Order.objects.create(
            tenant=self.other["tenant"], number="X-1", table_label="Takeaway"
        )
        self.contact(other_order.id, parcel_name="Nope", expect=404)
        other_order.refresh_from_db()
        self.assertEqual(other_order.parcel_name, "")

    def test_open_orders_list_carries_contact(self):
        order_id = self.sale("hold", parcel_name="Rahul", parcel_phone="9847012345").data["data"]["order"]["id"]
        res = self.client_for(self.cashier).get("/api/v1/orders/open/")
        self.assertEqual(res.status_code, 200, res.content)
        row = next(r for r in res.data["data"] if r["id"] == order_id)
        self.assertEqual((row["parcel_name"], row["parcel_phone"]), ("Rahul", "9847012345"))
