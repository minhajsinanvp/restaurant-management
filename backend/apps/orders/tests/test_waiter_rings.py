"""Waiter rings (waiter-rings.md): the order taker's due rings, Served / Given, snooze and Done."""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from apps.core.services import set_tenant_features
from apps.fiscal.tests.base import FiscalFixture
from apps.orders.models import Order, OrderLine
from apps.orders.services import add_order_line, create_order, send_to_kitchen, set_line_status
from apps.tables.services import create_table


class WaiterRingTests(FiscalFixture, TestCase):
    slug = "ringcafe"

    def setUp(self):
        cache.clear()
        self.make_shop()
        set_tenant_features(self.tenant, {"billing.pos", "orders.kds", "tables.floor", "inventory.stock"})
        self.tenant.ring_food_on = True
        self.tenant.ring_table_on = True
        self.tenant.ring_parcel_on = True
        self.tenant.save()
        self.table = create_table(tenant=self.tenant, code="T5")
        self.api = self.client_for(self.waiter)

    # --- helpers -----------------------------------------------------------------

    def _order(self, *, table=True, send=True, **kwargs) -> Order:
        order = create_order(
            tenant=self.tenant, table=self.table if table else None, taken_by=self.waiter, **kwargs
        )
        add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani, quantity=Decimal("1"))
        if send:
            send_to_kitchen(tenant=self.tenant, order=order)
        return order

    def _sent_ago(self, order: Order, minutes: float) -> None:
        order.lines.exclude(sent_at=None).update(sent_at=timezone.now() - timedelta(minutes=minutes))

    def _served_ago(self, order: Order, minutes: float) -> None:
        Order.objects.filter(pk=order.pk).update(served_at=timezone.now() - timedelta(minutes=minutes))

    def _rings(self, client=None) -> list[dict]:
        res = (client or self.api).get("/api/v1/orders/rings/")
        self.assertEqual(res.status_code, 200, res.content)
        return res.data["data"]["rings"]

    def _kinds(self, client=None) -> list[str]:
        return [r["kind"] for r in self._rings(client)]

    # --- feed --------------------------------------------------------------------

    def test_food_ring_after_the_minutes_for_the_taker_only(self):
        order = self._order()
        self._sent_ago(order, 10)
        self.assertEqual(self._rings(), [])
        self._sent_ago(order, 16)
        rings = self._rings()
        self.assertEqual(len(rings), 1)
        ring = rings[0]
        self.assertEqual(ring["kind"], "food")
        self.assertEqual(ring["order_id"], str(order.id))
        self.assertEqual(ring["table_label"], order.table_label)
        self.assertEqual(ring["token_label"], "")
        self.assertEqual(ring["minutes"], 15)
        self.assertEqual(ring["items"], 1)
        self.assertTrue(ring["key"].startswith(f"{order.id}:food:"))
        # another staff member's phone doesn't ring for it
        self.assertEqual(self._rings(self.client_for(self.cashier)), [])

    def test_feed_settings_and_slower_check_when_all_off(self):
        res = self.api.get("/api/v1/orders/rings/")
        data = res.data["data"]
        self.assertTrue(data["enabled"])
        self.assertEqual(data["check_every_s"], 60)
        self.assertEqual(data["settings"]["parcel"], {"on": True, "minutes": 20})
        self.tenant.ring_food_on = self.tenant.ring_table_on = self.tenant.ring_parcel_on = False
        self.tenant.save()
        order = self._order()
        self._sent_ago(order, 60)
        data = self.api.get("/api/v1/orders/rings/").data["data"]
        self.assertFalse(data["enabled"])
        self.assertEqual(data["check_every_s"], 300)
        self.assertEqual(data["rings"], [])

    def test_ring_switched_off_never_rings(self):
        self.tenant.ring_food_on = False
        self.tenant.save()
        order = self._order()
        self._sent_ago(order, 30)
        self.assertEqual(self._rings(), [])

    def test_nothing_sent_and_old_orders_do_not_ring(self):
        self._order(send=False)
        old = self._order(table=False)
        self._sent_ago(old, 7 * 60)  # outside the 6 h window
        self.assertEqual(self._rings(), [])

    # --- Served → table ring -------------------------------------------------------

    def test_served_ends_food_ring_and_starts_table_ring(self):
        order = self._order()
        self._sent_ago(order, 16)
        res = self.api.post(f"/api/v1/orders/{order.id}/served/", {}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIsNotNone(res.data["data"]["served_at"])
        self.assertEqual(res.data["data"]["status"], "served")
        line = order.lines.get()
        self.assertEqual(line.status, OrderLine.Status.SERVED)
        self.assertIsNone(line.ready_at)  # the kitchen's time, not the waiter's tap
        self.assertEqual(self._rings(), [])

        self._sent_ago(order, 40)
        self._served_ago(order, 21)
        self.assertEqual(self._kinds(), ["table"])

        res = self.api.post(f"/api/v1/orders/{order.id}/ring/", {"done": True}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIsNotNone(res.data["data"]["ring_closed_at"])
        self.assertEqual(self._rings(), [])

    def test_second_send_after_served_starts_food_ring_again(self):
        order = self._order()
        self._sent_ago(order, 30)
        self.api.post(f"/api/v1/orders/{order.id}/served/", {}, format="json")
        self._served_ago(order, 25)
        add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani, quantity=Decimal("1"))
        send_to_kitchen(tenant=self.tenant, order=order)
        self.assertEqual(self._rings(), [])  # the new send is fresh
        order.lines.filter(status=OrderLine.Status.PREPARING).update(
            sent_at=timezone.now() - timedelta(minutes=16)
        )
        self.assertEqual(self._kinds(), ["food"])

    def test_kitchen_screen_serving_every_dish_ends_food_ring(self):
        order = self._order()
        self._sent_ago(order, 16)
        set_line_status(tenant=self.tenant, line=order.lines.get(), status=OrderLine.Status.SERVED)
        order.refresh_from_db()
        self.assertIsNotNone(order.served_at)
        self.assertEqual(self._rings(), [])

    def test_bill_closed_ends_table_rings(self):
        order = self._order()
        self.api.post(f"/api/v1/orders/{order.id}/served/", {}, format="json")
        self._sent_ago(order, 40)
        self._served_ago(order, 25)
        self.assertEqual(self._kinds(), ["table"])
        Order.objects.filter(pk=order.pk).update(status=Order.Status.BILLED)
        self.assertEqual(self._rings(), [])

    def test_served_refused_before_any_send_and_on_cancelled(self):
        order = self._order(send=False)
        res = self.api.post(f"/api/v1/orders/{order.id}/served/", {}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertEqual(res.data["error"]["code"], "order_error")
        Order.objects.filter(pk=order.pk).update(status=Order.Status.CANCELLED)
        res = self.api.post(f"/api/v1/orders/{order.id}/served/", {}, format="json")
        self.assertEqual(res.status_code, 400, res.content)

    # --- parcel --------------------------------------------------------------------

    def test_parcel_rings_until_given_even_when_billed(self):
        order = self._order(table=False)
        self._sent_ago(order, 19)
        self.assertEqual(self._rings(), [])
        self._sent_ago(order, 21)
        Order.objects.filter(pk=order.pk).update(status=Order.Status.BILLED)
        rings = self._rings()
        self.assertEqual([r["kind"] for r in rings], ["parcel"])
        self.assertIsNone(rings[0]["table_id"])
        self.assertEqual(rings[0]["token_label"], order.token_label)
        res = self.api.post(f"/api/v1/orders/{order.id}/served/", {}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self._rings(), [])

    def test_quick_bill_never_rings(self):
        order = self._order(table=False, is_quick_bill=True)
        self._sent_ago(order, 30)
        self.assertEqual(self._rings(), [])

    # --- snooze --------------------------------------------------------------------

    def test_snooze_holds_the_ring_until_its_time(self):
        order = self._order()
        self._sent_ago(order, 16)
        res = self.api.post(f"/api/v1/orders/{order.id}/ring/", {"snooze_minutes": 5}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIsNotNone(res.data["data"]["ring_quiet_until"])
        self.assertEqual(self._rings(), [])
        Order.objects.filter(pk=order.pk).update(ring_quiet_until=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self._kinds(), ["food"])

    def test_ring_body_is_checked(self):
        order = self._order()
        for body in (
            {},
            {"snooze_minutes": 0},
            {"snooze_minutes": 61},
            {"snooze_minutes": True},
            {"snooze_minutes": "5"},
            {"done": False},
            {"done": True, "snooze_minutes": 5},
        ):
            with self.subTest(body=body):
                res = self.api.post(f"/api/v1/orders/{order.id}/ring/", body, format="json")
                self.assertEqual(res.status_code, 400, (body, res.content))
                self.assertEqual(res.data["error"]["code"], "validation_error")

    def test_unknown_order_is_not_found(self):
        missing = uuid.uuid4()
        for path, body in ((f"{missing}/ring/", {"done": True}), (f"{missing}/served/", {})):
            with self.subTest(path=path):
                res = self.api.post(f"/api/v1/orders/{path}", body, format="json")
                self.assertEqual(res.status_code, 404, res.content)
