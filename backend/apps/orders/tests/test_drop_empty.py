"""Empty orders: ``POST /api/v1/orders/<id>/drop-empty/`` — quick-bill.md § Leaving an empty bill.

A ticket left with no items is removed when nothing was ever done with it (its token goes
back when it is still the newest), cancelled when the kitchen already saw it, and never
listed or counted as an open order.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase

from apps.audit.models import AuditLog
from apps.cashdesk.selectors import open_orders_count
from apps.orders.empty_orders import give_back_token
from apps.orders.models import Order, OrderLine, TokenSequence
from apps.orders.services import (
    add_order_line,
    create_invoice_from_order,
    create_order,
    send_to_kitchen,
    void_order_line,
)
from apps.orders.tests.test_quick_sale import QuickSaleFixture
from apps.reporting.services import build_day_report
from apps.tables.models import Table
from apps.tables.services import create_table

D = Decimal


def drop_url(order_id) -> str:
    return f"/api/v1/orders/{order_id}/drop-empty/"


class DropEmptyTests(QuickSaleFixture, TestCase):
    slug = "dropcafe"

    def takeaway(self, *, items=()) -> Order:
        order = create_order(tenant=self.tenant, table_label="Takeaway", taken_by=self.cashier)
        for item, qty in items:
            add_order_line(tenant=self.tenant, order=order, menu_item=item, quantity=D(qty))
        return order

    def drop(self, order_id, *, user=None, expect=200):
        res = self.client_for(user or self.cashier).post(drop_url(order_id), {}, format="json")
        self.assertEqual(res.status_code, expect, res.content)
        return res

    def last_token(self) -> int:
        return TokenSequence.objects.for_tenant(self.tenant).get().last_value

    # --- never used → removed ------------------------------------------------------

    def test_empty_takeaway_is_removed_and_its_token_goes_back(self):
        order = self.takeaway()
        self.assertEqual(order.token_number, 1)
        res = self.drop(order.id)
        self.assertEqual(res.data["data"], {"result": "removed", "token_returned": True})
        self.assertFalse(Order.objects.filter(pk=order.id).exists())
        self.assertEqual(self.last_token(), 0)
        # The next bill gets the same token, and nothing counts as cancelled.
        self.assertEqual(self.takeaway().token_number, 1)
        self.assertFalse(Order.objects.for_tenant(self.tenant).filter(status="cancelled").exists())
        audit = AuditLog.objects.get(action="order.drop_empty", object_id=str(order.id))
        self.assertEqual(audit.payload["number"], order.number)
        self.assertEqual(audit.payload["token_number"], 1)
        self.assertTrue(audit.payload["token_returned"])

    def test_token_is_skipped_when_a_later_token_is_out(self):
        first = self.takeaway()
        second = self.takeaway()
        self.assertEqual((first.token_number, second.token_number), (1, 2))
        res = self.drop(first.id)
        self.assertEqual(res.data["data"], {"result": "removed", "token_returned": False})
        self.assertEqual(self.last_token(), 2)
        self.assertEqual(self.takeaway().token_number, 3)

    def test_dish_added_then_removed_before_the_kitchen_is_removed(self):
        order = self.takeaway(items=[(self.tea, "2")])
        line = order.lines.get()
        void_order_line(tenant=self.tenant, line=line, reason="Guest changed mind")
        res = self.drop(order.id)
        self.assertEqual(res.data["data"], {"result": "removed", "token_returned": True})
        self.assertFalse(OrderLine.objects.filter(pk=line.pk).exists())
        audit = AuditLog.objects.get(action="order.drop_empty", object_id=str(order.id))
        self.assertEqual(audit.payload["removed_lines"], [{"name": "QB Tea", "quantity": "2.000"}])

    def test_empty_table_order_is_removed_and_the_table_is_free(self):
        table = create_table(tenant=self.tenant, code="D1", name="D1")
        order = create_order(tenant=self.tenant, table=table, taken_by=self.waiter)
        table.refresh_from_db()
        self.assertEqual(table.status, Table.Status.OCCUPIED)
        res = self.drop(order.id, user=self.waiter)
        self.assertEqual(res.data["data"], {"result": "removed", "token_returned": False})
        table.refresh_from_db()
        self.assertEqual(table.status, Table.Status.FREE)

    def test_token_from_an_older_business_day_is_not_given_back(self):
        order = self.takeaway()
        yesterday = order.token_business_date - timedelta(days=1)
        Order.objects.filter(pk=order.pk).update(token_business_date=yesterday)
        TokenSequence.objects.filter(tenant=self.tenant).update(business_date=yesterday)
        order.refresh_from_db()
        self.assertFalse(give_back_token(tenant=self.tenant, order=order))
        self.assertEqual(TokenSequence.objects.get(tenant=self.tenant).last_value, 1)

    # --- used → cancelled ----------------------------------------------------------

    def test_items_sent_to_the_kitchen_then_voided_is_a_real_cancel(self):
        order = self.takeaway(items=[(self.tea, "1")])
        send_to_kitchen(tenant=self.tenant, order=order)
        line = order.lines.get()
        void_order_line(tenant=self.tenant, line=line, reason="Guest left")
        res = self.drop(order.id)
        self.assertEqual(res.data["data"], {"result": "cancelled", "token_returned": False})
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertEqual(self.last_token(), 1)  # the kitchen saw Token 1: never handed out again
        audit = AuditLog.objects.get(action="order.cancel", object_id=str(order.id))
        self.assertEqual(audit.payload["reason"], "No items left")

    # --- refused -------------------------------------------------------------------

    def test_order_with_items_is_refused(self):
        order = self.takeaway(items=[(self.tea, "1")])
        res = self.drop(order.id, expect=409)
        self.assertEqual(res.data["error"]["code"], "not_empty")
        self.assertTrue(Order.objects.filter(pk=order.id, status="open").exists())
        self.assertEqual(self.last_token(), 1)

    def test_closed_order_is_refused(self):
        order = self.takeaway()
        Order.objects.filter(pk=order.pk).update(status=Order.Status.CANCELLED)
        res = self.drop(order.id, expect=409)
        self.assertEqual(res.data["error"]["code"], "order_closed")

    def test_order_with_a_bill_is_refused(self):
        order = self.takeaway(items=[(self.tea, "1")])
        create_invoice_from_order(tenant=self.tenant, order=order)
        order.refresh_from_db()
        self.assertIsNotNone(order.invoice_id)
        OrderLine.objects.filter(order=order).update(status=OrderLine.Status.VOID, invoice=None)
        res = self.drop(order.id, expect=409)
        self.assertEqual(res.data["error"]["code"], "has_bill")
        self.assertTrue(Order.objects.filter(pk=order.id).exists())

    def test_another_shops_order_is_not_found(self):
        other = create_order(tenant=self.other["tenant"], table_label="Takeaway")
        res = self.drop(other.id, expect=404)
        self.assertEqual(res.data["error"]["code"], "not_found")
        self.assertTrue(Order.objects.filter(pk=other.id).exists())

    # --- never listed or counted ---------------------------------------------------

    def test_empty_orders_are_not_open_orders(self):
        empty = self.takeaway()
        voided = self.takeaway(items=[(self.puff, "1")])
        void_order_line(tenant=self.tenant, line=voided.lines.get(), reason="Wrong item")
        full = self.takeaway(items=[(self.tea, "1")])
        res = self.client_for(self.cashier).get("/api/v1/orders/open/")
        self.assertEqual(res.status_code, 200, res.content)
        ids = {row["id"] for row in res.data["data"]}
        self.assertEqual(ids, {str(full.id)})
        self.assertNotIn(str(empty.id), ids)
        self.assertEqual(open_orders_count(self.tenant, full.branch), 1)
        report = build_day_report(tenant=self.tenant)
        self.assertEqual(report["open_orders"], 1)
