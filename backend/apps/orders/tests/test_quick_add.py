"""Add items to a printed bill: ``POST /api/v1/orders/<id>/quick-add/`` —
docs/v2/types/quick-bill.md § Add items to a printed bill.

New order lines go on the order's one open bill in one transaction; the kitchen gets only
the new lines; an updated pre-bill prints (and is marked) unless ``print_pre_bill`` is false.
"""
from __future__ import annotations

import uuid
from decimal import Decimal

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.models import Invoice, InvoiceLine, Payment
from apps.billing.services import discard_open_invoice
from apps.catalog.models import MenuItem
from apps.orders.models import Order, OrderLine
from apps.orders.services import add_order_line, create_invoice_from_order, create_order
from apps.orders.tests.test_quick_sale import QuickSaleFixture
from apps.printjobs.models import PrintJob

D = Decimal


class QuickAddFixture(QuickSaleFixture):
    def quick_add(self, order_id, lines=None, *, user=None, expect=200, headers=None, **body):
        if lines is None:
            lines = [{"menu_item_id": str(self.puff.id), "quantity": "1"}]
        res = self.client_for(user or self.cashier).post(
            f"/api/v1/orders/{order_id}/quick-add/",
            {"lines": lines, **body},
            format="json",
            **(headers or {}),
        )
        if expect is not None:
            self.assertEqual(res.status_code, expect, res.content)
        return res

    def printed_bill(self, **body) -> tuple[str, Invoice]:
        """Quick bill "Print bill · pay later": 3 tea + 1 puff = 67.00, open; the print app
        printed its pre-bill (marker 67.00)."""
        data = self.sale("bill", **body).data["data"]
        self.app_prints_pre_bills()
        return data["order"]["id"], Invoice.objects.get(pk=data["invoice"]["id"])

    def settle(self, invoice_id, body, *, expect=200):
        res = self.client_for(self.cashier).post(
            f"/api/v1/billing/invoices/{invoice_id}/settle/", body, format="json"
        )
        self.assertEqual(res.status_code, expect, res.content)
        return res

    def snapshot(self, order_id) -> tuple:
        """What a refused quick-add must leave untouched."""
        return (
            OrderLine.objects.for_tenant(self.tenant).filter(order_id=order_id).count(),
            InvoiceLine.objects.for_tenant(self.tenant).count(),
            list(Invoice.objects.for_tenant(self.tenant).values_list("id", "total", "status")),
            PrintJob.objects.for_tenant(self.tenant).count(),
            AuditLog.objects.filter(tenant=self.tenant, action="invoice.add_items").count(),
        )


class QuickAddTests(QuickAddFixture, TestCase):
    slug = "qadd"

    def test_adds_to_the_same_bill_prints_an_updated_pre_bill_then_settles(self):
        order_id, inv = self.printed_bill()
        old_line_ids = set(
            OrderLine.objects.filter(order_id=order_id).values_list("id", flat=True)
        )
        res = self.quick_add(order_id)
        self.assertNotIn("replayed", res.data["meta"])
        data = res.data["data"]
        invoice = data["invoice"]
        # Same open bill, recalculated: 3 tea + 2 puff = 36 + 1.80 + 50 + 9.00 = 96.80 → 97.00.
        self.assertEqual(invoice["id"], str(inv.id))
        self.assertEqual(invoice["status"], Invoice.Status.OPEN)
        self.assertTrue(invoice["number"].startswith("OPEN-"))
        self.assertEqual((invoice["total"], invoice["amount_due"]), ("97.00", "97.00"))
        self.assertEqual(len(invoice["lines"]), 3)
        self.assertEqual(Invoice.objects.for_tenant(self.tenant).count(), 1)
        # The new order line is on the bill, at its snapshot price, linked both ways.
        (new_line,) = OrderLine.objects.filter(order_id=order_id).exclude(id__in=old_line_ids)
        self.assertEqual(new_line.invoice_id, inv.id)
        self.assertEqual(new_line.status, OrderLine.Status.PENDING)  # no kitchen in this shop
        inv_line = InvoiceLine.objects.get(order_line_id=new_line.id)
        self.assertEqual((inv_line.invoice_id, inv_line.unit_price), (inv.id, D("25.00")))
        self.assertEqual(
            set(OrderLine.objects.filter(order_id=order_id).values_list("invoice_id", flat=True)),
            {inv.id},
        )
        self.assertEqual(len(data["order"]["lines"]), 3)
        self.assertEqual(data["order"]["id"], order_id)
        # Updated pre-bill (order-linked, never the original) with the new total, marked
        # once the print app says it printed (till then the guest's slip is the old one).
        first_pre, second_pre = self.jobs(PrintJob.Kind.BILL)
        self.assertIsNone(second_pre.invoice_id)
        self.assertEqual(str(second_pre.order_id), order_id)
        self.assertEqual(second_pre.payload["total"], "97.00")
        self.assertIs(second_pre.payload["is_provisional"], True)
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_total, D("67.00"))
        self.assertIsNotNone(invoice["pre_bill_printed_at"])
        self.app_prints_pre_bills()
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_total, D("97.00"))
        # Audit.
        row = AuditLog.objects.get(tenant=self.tenant, action="invoice.add_items")
        self.assertEqual(row.object_id, str(inv.id))
        self.assertEqual(row.actor_id, self.cashier.id)
        self.assertEqual(
            row.payload,
            {
                "order_id": order_id,
                "line_ids": [str(new_line.id)],
                "total_before": "67.00",
                "total_after": "97.00",
            },
        )
        # Pay with the returned amount due.
        settled = self.settle(inv.id, {"method": "cash", "expected_due": invoice["amount_due"]})
        self.assertEqual(settled.data["data"]["status"], Invoice.Status.CLOSED)
        self.assertEqual(settled.data["data"]["amount_paid"], "97.00")
        self.assertEqual(Order.objects.get(pk=order_id).status, Order.Status.BILLED)

    def test_kitchen_gets_an_add_on_kot_with_only_the_new_lines(self):
        self.set_flags(print_kot_on_send=True)
        order_id, inv = self.printed_bill()
        (first_kot,) = self.jobs(PrintJob.Kind.KOT)
        self.assertEqual(first_kot.payload["kot_type"], "new")
        order = Order.objects.get(pk=order_id)
        # A line someone put on the ticket without sending: quick-add must not fire it.
        stray = add_order_line(tenant=self.tenant, order=order, menu_item=self.tea, quantity=D("1"))
        res = self.quick_add(
            order_id,
            [{"menu_item_id": str(self.puff.id), "quantity": "2", "kitchen_note": "extra hot"}],
        )
        _, addon = self.jobs(PrintJob.Kind.KOT)
        self.assertEqual(addon.payload["kot_type"], "addon")
        self.assertIs(addon.payload["is_addon"], True)
        self.assertEqual(
            [(ln["name"], ln["quantity"], ln["kitchen_note"]) for ln in addon.payload["lines"]],
            [("QB Puff", "2", "extra hot")],
        )
        new_line = OrderLine.objects.get(order_id=order_id, menu_item=self.puff, quantity=D("2"))
        self.assertEqual(new_line.status, OrderLine.Status.PREPARING)
        stray.refresh_from_db()
        self.assertEqual(stray.status, OrderLine.Status.PENDING)
        self.assertIsNone(stray.invoice_id)  # only the new lines go on the bill
        self.assertEqual(len(res.data["data"]["invoice"]["lines"]), 3)

    def test_parcel_bill_charges_packing_on_the_new_lines(self):
        self.set_flags(packing_charge_enabled=True)
        order_id, inv = self.printed_bill(is_parcel=True)
        self.assertEqual(inv.packing_charge_amount, D("5.00"))
        invoice = self.quick_add(order_id).data["data"]["invoice"]
        # 37.80 tea + 2 × (25 + 5 packing) × 1.18 = 70.80 → 108.60 → 109.00.
        self.assertEqual(invoice["packing_charge_amount"], "10.00")
        self.assertEqual(invoice["total"], "109.00")

    def test_print_pre_bill_false_prints_nothing_and_paying_prints_the_tax_invoice(self):
        self.set_flags(paid_bill_print="skip_after_pre_bill")
        order_id, inv = self.printed_bill()
        self.assertEqual(inv.pre_bill_total, D("67.00"))
        invoice = self.quick_add(order_id, print_pre_bill=False).data["data"]["invoice"]
        self.assertEqual(len(self.jobs(PrintJob.Kind.BILL)), 1)  # only the first pre-bill
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_total, D("67.00"))  # old marker, no longer the total
        res = self.settle(inv.id, {"method": "upi", "expected_due": invoice["amount_due"]})
        self.assertIs(res.data["meta"]["bill_print_skipped"], False)
        (tax_job,) = PrintJob.objects.filter(invoice=inv, kind=PrintJob.Kind.BILL)
        self.assertEqual(tax_job.payload["total"], "97.00")
        self.assertFalse(tax_job.payload["is_duplicate"])

    def test_updated_pre_bill_then_settle_skips_the_second_print_when_asked(self):
        self.set_flags(paid_bill_print="skip_after_pre_bill")
        order_id, inv = self.printed_bill()
        invoice = self.quick_add(order_id).data["data"]["invoice"]
        self.app_prints_pre_bills()
        res = self.settle(inv.id, {"method": "cash", "expected_due": invoice["amount_due"]})
        self.assertIs(res.data["meta"]["bill_print_skipped"], True)
        self.assertFalse(PrintJob.objects.filter(invoice=inv, kind=PrintJob.Kind.BILL).exists())

    def test_no_pre_bill_when_bill_printing_is_off(self):
        order_id, inv = self.printed_bill()
        self.set_flags(print_bill_on_close=False)
        self.quick_add(order_id)
        self.assertEqual(len(self.jobs(PrintJob.Kind.BILL)), 1)
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_total, D("67.00"))

    def test_idempotency_key_replay_adds_once(self):
        order_id, inv = self.printed_bill()
        key = {"HTTP_IDEMPOTENCY_KEY": f"qa-{uuid.uuid4()}"}
        first = self.quick_add(order_id, headers=key)
        before = self.snapshot(order_id)
        again = self.quick_add(order_id, headers=key)
        self.assertEqual(again["Idempotent-Replayed"], "true")
        self.assertIs(again.data["meta"]["replayed"], True)
        self.assertEqual(again.data["data"]["invoice"]["total"], first.data["data"]["invoice"]["total"])
        self.assertEqual(self.snapshot(order_id), before)
        # A new key is a new add.
        self.quick_add(order_id, headers={"HTTP_IDEMPOTENCY_KEY": f"qa-{uuid.uuid4()}"})
        self.assertEqual(
            OrderLine.objects.filter(order_id=order_id, menu_item=self.puff).count(), 3
        )


class QuickAddRefusedTests(QuickAddFixture, TestCase):
    slug = "qaddno"

    def assert_409(self, res, code):
        self.assertEqual(res.status_code, 409, res.content)
        self.assertEqual(res.data["error"]["code"], code)

    def test_paid_bill_is_bill_not_open(self):
        order_id, inv = self.printed_bill()
        self.settle(inv.id, {"method": "cash"})
        before = self.snapshot(order_id)
        res = self.quick_add(order_id, expect=409)
        self.assert_409(res, "bill_not_open")
        self.assertEqual(
            res.data["error"]["message"],
            "This order has no open bill: it was paid, discarded or cancelled. "
            "Start a new bill for the extra items.",
        )
        self.assertEqual(
            res.data["error"]["details"],
            {"order_status": Order.Status.BILLED, "invoice_status": Invoice.Status.CLOSED},
        )
        self.assertEqual(self.snapshot(order_id), before)

    def test_discarded_bill_is_bill_not_open(self):
        order_id, inv = self.printed_bill()
        discard_open_invoice(tenant=self.tenant, invoice=inv)
        before = self.snapshot(order_id)
        res = self.quick_add(order_id, expect=409)
        self.assert_409(res, "bill_not_open")
        self.assertIsNone(res.data["error"]["details"]["invoice_status"])
        self.assertEqual(self.snapshot(order_id), before)

    def test_held_order_without_a_bill_is_bill_not_open(self):
        order_id = self.sale("hold").data["data"]["order"]["id"]
        self.assert_409(self.quick_add(order_id, expect=409), "bill_not_open")
        self.assertEqual(OrderLine.objects.filter(order_id=order_id).count(), 2)

    def test_split_bill_is_409(self):
        order = create_order(tenant=self.tenant, table_label="T9")
        first = add_order_line(tenant=self.tenant, order=order, menu_item=self.tea, quantity=D("1"))
        add_order_line(tenant=self.tenant, order=order, menu_item=self.puff, quantity=D("1"))
        create_invoice_from_order(tenant=self.tenant, order=order, line_ids=[first.id])
        create_invoice_from_order(tenant=self.tenant, order=order)
        before = self.snapshot(order.id)
        res = self.quick_add(order.id, expect=409)
        self.assert_409(res, "split_bill")
        self.assertEqual(
            res.data["error"]["message"],
            "This order's items are on 2 open bills. Add the items on the ticket.",
        )
        self.assertEqual(
            set(res.data["error"]["details"]["invoice_ids"]),
            {str(i) for i in Invoice.objects.for_tenant(self.tenant).values_list("id", flat=True)},
        )
        self.assertEqual(self.snapshot(order.id), before)

    def test_unavailable_item_saves_nothing(self):
        order_id, inv = self.printed_bill()
        MenuItem.objects.filter(pk=self.tea.pk).update(is_available=False)
        before = self.snapshot(order_id)
        res = self.quick_add(
            order_id,
            [
                {"menu_item_id": str(self.puff.id), "quantity": "1"},  # fine, rolled back too
                {"menu_item_id": str(self.tea.id), "quantity": "1"},
            ],
            expect=400,
        )
        self.assertEqual(res.data["error"]["code"], "item_unavailable")
        self.assertEqual(res.data["error"]["details"]["menu_item_id"], str(self.tea.id))
        self.assertEqual(self.snapshot(order_id), before)
        inv.refresh_from_db()
        self.assertEqual((inv.total, inv.pre_bill_total), (D("67.00"), D("67.00")))

    def test_billing_rights(self):
        order_id, _ = self.printed_bill()
        self.quick_add(order_id, user=self.waiter)  # waiters_can_bill on by default
        self.set_flags(waiters_can_bill=False)
        before = self.snapshot(order_id)
        res = self.quick_add(order_id, user=self.waiter, expect=403)
        self.assertEqual(res.data["error"]["code"], "bill_forbidden")
        self.assertEqual(self.snapshot(order_id), before)

    def test_other_shops_order_or_item_is_404(self):
        theirs = self.client_for(self.other["cashier"]).post(
            "/api/v1/orders/quick-sale/",
            {"action": "bill", "lines": [{"menu_item_id": str(self.other["tea"].id), "quantity": "1"}]},
            format="json",
        ).data["data"]
        res = self.quick_add(theirs["order"]["id"], expect=404)
        self.assertEqual(res.data["error"]["code"], "not_found")
        their_inv = Invoice.objects.get(pk=theirs["invoice"]["id"])
        self.assertEqual(their_inv.lines.count(), 1)
        # Their item on my bill.
        order_id, inv = self.printed_bill()
        before = self.snapshot(order_id)
        res = self.quick_add(
            order_id, [{"menu_item_id": str(self.other["puff"].id), "quantity": "1"}], expect=404
        )
        self.assertEqual(res.data["error"]["details"], {"menu_item_id": str(self.other["puff"].id)})
        self.assertEqual(self.snapshot(order_id), before)
        # Their staff on my order (my shop header): refused by the tenant check.
        api = APIClient()
        api.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=self.other['cashier'])[0].key}",
            HTTP_X_TENANT_SLUG=self.tenant.slug,
        )
        res = api.post(
            f"/api/v1/orders/{order_id}/quick-add/",
            {"lines": [{"menu_item_id": str(self.puff.id), "quantity": "1"}]},
            format="json",
        )
        self.assertEqual(res.status_code, 403)
        self.assertEqual(self.snapshot(order_id), before)

    def test_validation(self):
        order_id, _ = self.printed_bill()
        cases = (
            ({"lines": []}, "Add at least one item."),
            ({}, "Add at least one item."),
            ({"lines": [{"menu_item_id": str(self.tea.id), "quantity": "0"}]},
             "Quantity must be more than 0."),
            ({"lines": [{"menu_item_id": str(self.tea.id)}], "print_pre_bill": "maybe"}, None),
        )
        for body, message in cases:
            with self.subTest(body=str(body)[:50]):
                res = self.client_for(self.cashier).post(
                    f"/api/v1/orders/{order_id}/quick-add/", body, format="json"
                )
                self.assertEqual(res.status_code, 400, res.content)
                self.assertEqual(res.data["error"]["code"], "validation_error")
                if message:
                    self.assertEqual(res.data["error"]["message"], message)
        self.assertEqual(OrderLine.objects.filter(order_id=order_id).count(), 2)
        self.assertFalse(Payment.objects.for_tenant(self.tenant).exists())
