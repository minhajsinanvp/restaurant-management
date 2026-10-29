"""Service speed — saved kitchen times and normal minutes (service-speed.md § 1, § 2, § 4).

``OrderLine.sent_at`` / ``ready_at`` on every firing path and every KDS bump; learned / set /
no normal minutes; the order line and KDS line JSON.
"""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.catalog.models import Category, MenuItem
from apps.catalog.services import create_menu_item
from apps.core.models import Tenant, User
from apps.core.services import provision_trial_tenant
from apps.orders.kitchen_times import (
    LEARN_MIN_LINES,
    kds_normal_minutes,
    learned_minutes,
    normal_times_for_items,
)
from apps.orders.models import Order, OrderLine
from apps.orders.services import (
    add_order_line,
    create_order,
    send_to_kitchen,
    set_line_status,
    void_order_line,
)

D = Decimal
S = OrderLine.Status


class KitchenTimesFixture:
    slug = "ktimes"

    @classmethod
    def make_shop(cls, slug: str) -> dict:
        tenant = provision_trial_tenant(
            slug=slug,
            name=f"{slug} cafe",
            owner_email=f"owner@{slug}.test",
            password="pass12345",
        )  # small preset: kitchen screen on
        Tenant.objects.filter(pk=tenant.pk).update(print_kot_on_send=False)
        tenant.refresh_from_db()
        category = Category.objects.for_tenant(tenant).order_by("sort_order").first()
        return {
            "tenant": tenant,
            "owner": User.objects.get(email=f"owner@{slug}.test"),
            "kitchen": User.objects.create_user(
                tenant=tenant, login_name=f"{slug}k", password="pass12345",
                role=User.Role.KITCHEN,
            ),
            "biryani": create_menu_item(
                tenant=tenant, category=category, name="KT Biryani", base_price=D("180.00"),
            ),
            "porotta": create_menu_item(
                tenant=tenant, category=category, name="KT Porotta", base_price=D("15.00"),
            ),
            "tea": create_menu_item(
                tenant=tenant, category=category, name="KT Tea", base_price=D("12.00"),
                cooking_time=False,
            ),
        }

    @classmethod
    def setUpTestData(cls):
        for key, value in cls.make_shop(cls.slug).items():
            setattr(cls, key, value)

    def setUp(self):
        self.tenant.refresh_from_db()

    def client_for(self, user: User) -> APIClient:
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=user)[0].key}",
            HTTP_X_TENANT_SLUG=user.tenant.slug,
        )
        return client

    def order(self, *items, tenant=None) -> Order:
        tenant = tenant or self.tenant
        order = create_order(tenant=tenant, table_label="T1")
        for item in items or (self.biryani, self.porotta):
            add_order_line(tenant=tenant, order=order, menu_item=item, quantity=D("1"))
        return order

    def lines(self, order: Order) -> list[OrderLine]:
        return list(OrderLine.objects.filter(order=order).order_by("created_at", "id"))


class SentAtTests(KitchenTimesFixture, TestCase):
    def test_one_send_one_timestamp_and_a_later_send_its_own(self):
        order = self.order()
        t1 = timezone.now() - timedelta(minutes=10)
        with mock.patch("apps.orders.services.timezone.now", return_value=t1):
            send_to_kitchen(tenant=self.tenant, order=order)
        a, b = self.lines(order)
        self.assertEqual((a.sent_at, b.sent_at), (t1, t1))
        self.assertIsNone(a.ready_at)

        add_order_line(tenant=self.tenant, order=order, menu_item=self.tea, quantity=D("2"))
        send_to_kitchen(tenant=self.tenant, order=order)
        a, b, c = self.lines(order)
        self.assertEqual((a.sent_at, b.sent_at), (t1, t1))  # earlier lines not re-stamped
        self.assertGreater(c.sent_at, t1)

    def test_pending_line_has_no_sent_at(self):
        order = self.order()
        self.assertTrue(all(line.sent_at is None for line in self.lines(order)))

    def test_send_only_some_lines(self):
        order = self.order()
        first, second = self.lines(order)
        send_to_kitchen(tenant=self.tenant, order=order, line_ids=[first.id])
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertIsNotNone(first.sent_at)
        self.assertIsNone(second.sent_at)

    def test_api_send_kitchen_and_line_json(self):
        order = self.order()
        res = self.client_for(self.owner).post(f"/api/v1/orders/{order.id}/send-kitchen/")
        self.assertEqual(res.status_code, 200, res.content)
        lines = res.data["data"]["lines"]
        self.assertTrue(all(line["sent_at"] for line in lines))
        self.assertEqual(len({line["sent_at"] for line in lines}), 1)  # same string per send
        self.assertTrue(all(line["ready_at"] is None for line in lines))

    def test_quick_sale_fires_with_sent_at_and_a_replay_keeps_it(self):
        body = {
            "client_uuid": str(uuid.uuid4()),
            "action": "pay",
            "payment": {"method": "cash"},
            "lines": [
                {"menu_item_id": str(self.biryani.id), "quantity": "1"},
                {"menu_item_id": str(self.tea.id), "quantity": "1"},
            ],
        }
        client = self.client_for(self.owner)
        res = client.post("/api/v1/orders/quick-sale/", body, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        order_id = res.data["data"]["order"]["id"]
        sent = {line.sent_at for line in OrderLine.objects.filter(order_id=order_id)}
        self.assertEqual(len(sent), 1)
        self.assertIsNotNone(next(iter(sent)))

        replay = client.post("/api/v1/orders/quick-sale/", body, format="json")  # offline replay
        self.assertIn(replay.status_code, (200, 201), replay.content)
        self.assertEqual(
            {line.sent_at for line in OrderLine.objects.filter(order_id=order_id)}, sent
        )

    def test_quick_sale_without_a_kitchen_leaves_lines_unsent(self):
        from apps.core.models import PlanFeature

        PlanFeature.objects.filter(plan=self.tenant.plan, feature_key="orders.kds").update(
            enabled=False
        )
        body = {
            "action": "pay",
            "payment": {"method": "cash"},
            "lines": [{"menu_item_id": str(self.biryani.id), "quantity": "1"}],
        }
        res = self.client_for(self.owner).post("/api/v1/orders/quick-sale/", body, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        line = OrderLine.objects.get(order_id=res.data["data"]["order"]["id"])
        self.assertIsNone(line.sent_at)

    def test_checkout_fires_pending_lines_with_sent_at(self):
        order = self.order()
        client = self.client_for(self.owner)
        preview = client.get(f"/api/v1/orders/{order.id}/bill-preview/")
        self.assertEqual(preview.status_code, 200, preview.content)
        total = preview.data["data"]["total"]
        res = client.post(
            f"/api/v1/orders/{order.id}/checkout/",
            {"action": "pay", "payment": {"method": "cash"}, "expected_total": total},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        sent = {line.sent_at for line in self.lines(order)}
        self.assertEqual(len(sent), 1)
        self.assertIsNotNone(next(iter(sent)))

    def test_quick_add_fires_the_new_lines_as_their_own_send(self):
        client = self.client_for(self.owner)
        res = client.post(
            "/api/v1/orders/quick-sale/",
            {"action": "bill", "lines": [{"menu_item_id": str(self.biryani.id), "quantity": "1"}]},
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        order_id = res.data["data"]["order"]["id"]
        first = OrderLine.objects.get(order_id=order_id)
        res = client.post(
            f"/api/v1/orders/{order_id}/quick-add/",
            {"lines": [{"menu_item_id": str(self.porotta.id), "quantity": "2"}],
             "print_pre_bill": False},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        added = OrderLine.objects.get(order_id=order_id, menu_item=self.porotta)
        first.refresh_from_db()
        self.assertIsNotNone(added.sent_at)
        self.assertGreater(added.sent_at, first.sent_at)


class ReadyAtTests(KitchenTimesFixture, TestCase):
    def sent_order(self) -> tuple[Order, OrderLine]:
        order = self.order(self.biryani)
        send_to_kitchen(tenant=self.tenant, order=order)
        return order, self.lines(order)[0]

    def bump(self, line, status, actor=None) -> OrderLine:
        set_line_status(tenant=self.tenant, line=line, status=status, actor=actor)
        line.refresh_from_db()
        return line

    def test_ready_sets_ready_at_and_served_keeps_it(self):
        _order, line = self.sent_order()
        t_ready = timezone.now() + timedelta(minutes=12)
        with mock.patch("apps.orders.services.timezone.now", return_value=t_ready):
            line = self.bump(line, S.READY)
        self.assertEqual(line.ready_at, t_ready)
        line = self.bump(line, S.SERVED)
        self.assertEqual(line.ready_at, t_ready)  # never moved later

    def test_straight_to_served_sets_ready_at(self):
        _order, line = self.sent_order()
        line = self.bump(line, S.SERVED)
        self.assertIsNotNone(line.ready_at)

    def test_recall_to_preparing_clears_and_next_ready_sets_again(self):
        _order, line = self.sent_order()
        first = timezone.now() + timedelta(minutes=5)
        with mock.patch("apps.orders.services.timezone.now", return_value=first):
            line = self.bump(line, S.READY)
        line = self.bump(line, S.PREPARING, actor=self.owner)  # manager recall
        self.assertIsNone(line.ready_at)
        self.assertIsNotNone(line.sent_at)  # the send time stays
        second = timezone.now() + timedelta(minutes=9)
        with mock.patch("apps.orders.services.timezone.now", return_value=second):
            line = self.bump(line, S.READY)
        self.assertEqual(line.ready_at, second)

    def test_recall_served_to_ready_keeps_ready_at(self):
        _order, line = self.sent_order()
        line = self.bump(line, S.READY)
        ready_at = line.ready_at
        line = self.bump(line, S.SERVED)
        line = self.bump(line, S.READY, actor=self.owner)
        self.assertEqual(line.ready_at, ready_at)

    def test_kds_bump_of_a_pending_line_is_its_own_send(self):
        order = self.order(self.biryani)
        line = self.lines(order)[0]
        line = self.bump(line, S.READY)
        self.assertIsNotNone(line.sent_at)
        self.assertIsNotNone(line.ready_at)

    def test_same_status_again_changes_nothing(self):
        _order, line = self.sent_order()
        line = self.bump(line, S.READY)
        ready_at = line.ready_at
        later = timezone.now() + timedelta(minutes=30)
        with mock.patch("apps.orders.services.timezone.now", return_value=later):
            line = self.bump(line, S.READY)
        self.assertEqual(line.ready_at, ready_at)

    def test_void_keeps_both_times(self):
        _order, line = self.sent_order()
        line = self.bump(line, S.READY)
        void_order_line(tenant=self.tenant, line=line, reason="Wrong dish", actor=self.owner)
        line.refresh_from_db()
        self.assertEqual(line.status, S.VOID)
        self.assertIsNotNone(line.sent_at)
        self.assertIsNotNone(line.ready_at)

    def test_api_ready_bump_returns_ready_at(self):
        _order, line = self.sent_order()
        res = self.client_for(self.kitchen).post(
            f"/api/v1/orders/lines/{line.id}/status/", {"status": "ready"}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.content)
        row = next(r for r in res.data["data"]["lines"] if r["id"] == str(line.id))
        self.assertIsNotNone(row["ready_at"])
        self.assertIsNotNone(row["sent_at"])


class NormalMinutesTests(KitchenTimesFixture, TestCase):
    def timed_line(self, item, minutes: float, *, days_ago: float = 1, void: bool = False,
                   ready: bool = True, tenant=None) -> OrderLine:
        tenant = tenant or self.tenant
        order = create_order(tenant=tenant, table_label="T")
        line = add_order_line(tenant=tenant, order=order, menu_item=item, quantity=D("1"))
        sent = timezone.now() - timedelta(days=days_ago)
        OrderLine.objects.filter(pk=line.pk).update(
            status=S.VOID if void else S.SERVED,
            sent_at=sent,
            ready_at=sent + timedelta(minutes=minutes) if ready else None,
        )
        return line

    def normal(self, item):
        item.refresh_from_db()
        return normal_times_for_items(self.tenant, [item])[item.id]

    def test_nothing_learned_nothing_set(self):
        n = self.normal(self.biryani)
        self.assertEqual((n.minutes, n.source, n.learned_lines), (None, None, 0))

    def test_set_minutes_until_five_lines_then_learned(self):
        MenuItem.objects.filter(pk=self.biryani.pk).update(cook_minutes=20)
        for minutes in (10, 12, 14, 16):
            self.timed_line(self.biryani, minutes)
        n = self.normal(self.biryani)
        self.assertEqual((n.minutes, n.source, n.learned_lines), (20.0, "set", 4))
        self.assertIsNone(n.learned_minutes)

        self.timed_line(self.biryani, 30)
        n = self.normal(self.biryani)
        self.assertEqual(LEARN_MIN_LINES, 5)
        self.assertEqual((n.minutes, n.source, n.learned_lines), (14.0, "learned", 5))

    def test_even_count_median_and_one_decimal(self):
        for seconds in (600, 610, 700, 725, 800, 900):  # median (700 + 725) / 2 = 712.5 s
            self.timed_line(self.porotta, seconds / 60)
        n = self.normal(self.porotta)
        self.assertEqual(n.minutes, 11.9)  # 11.875 → 11.9
        self.assertEqual(n.source, "learned")

    def test_left_out_lines(self):
        for minutes in (10, 10, 10, 10):
            self.timed_line(self.biryani, minutes)
        self.timed_line(self.biryani, 0.25)  # 15 s: a mis-tap
        self.timed_line(self.biryani, 95)  # forgotten on the screen
        self.timed_line(self.biryani, 10, void=True)
        self.timed_line(self.biryani, 10, days_ago=31)  # outside the 30 days
        self.timed_line(self.biryani, 10, ready=False)  # Ready never tapped
        n = self.normal(self.biryani)
        self.assertEqual((n.source, n.learned_lines), (None, 4))
        self.timed_line(self.biryani, 0.5)  # exactly 30 s counts
        n = self.normal(self.biryani)
        self.assertEqual((n.source, n.learned_lines, n.minutes), ("learned", 5, 10.0))

    def test_one_query_for_many_items_and_tenant_scoped(self):
        other = self.make_shop(f"{self.slug}x")
        for _ in range(5):
            self.timed_line(other["biryani"], 50, tenant=other["tenant"])
        items = list(MenuItem.objects.for_tenant(self.tenant))
        with CaptureQueriesContext(connection) as ctx:
            normals = normal_times_for_items(self.tenant, items)
        self.assertEqual(len(ctx.captured_queries), 1)
        self.assertEqual(len(normals), len(items))
        self.assertEqual(learned_minutes(self.tenant), {})  # the other shop's lines never count

    def test_item_json_and_kds_line(self):
        for minutes in (8, 9, 10, 11, 12):
            self.timed_line(self.biryani, minutes)
        MenuItem.objects.filter(pk=self.tea.pk).update(cook_minutes=3)
        client = self.client_for(self.owner)
        rows = {r["id"]: r for r in client.get("/api/v1/catalog/items/").data["data"]}
        biryani = rows[str(self.biryani.id)]
        self.assertEqual(
            (biryani["cooking_time"], biryani["cook_minutes"], biryani["normal_minutes"],
             biryani["normal_source"], biryani["learned_lines"]),
            (True, None, 10.0, "learned", 5),
        )
        tea = rows[str(self.tea.id)]
        self.assertEqual((tea["cooking_time"], tea["normal_minutes"], tea["normal_source"]),
                         (False, 3.0, "set"))

        order = self.order(self.biryani, self.tea, self.porotta)
        send_to_kitchen(tenant=self.tenant, order=order)
        kds = self.client_for(self.kitchen).get("/api/v1/orders/kds/")
        self.assertEqual(kds.status_code, 200, kds.content)
        ticket = next(o for o in kds.data["data"] if o["id"] == str(order.id))
        by_item = {line["menu_item"]: line for line in ticket["lines"]}
        self.assertEqual(by_item[self.biryani.id]["normal_minutes"], 10.0)
        self.assertIsNone(by_item[self.tea.id]["normal_minutes"])  # cooking time off
        self.assertIsNone(by_item[self.porotta.id]["normal_minutes"])  # no normal
        self.assertTrue(all(line["sent_at"] for line in ticket["lines"]))

    def test_kds_fixed_queries(self):
        def poll() -> int:
            with CaptureQueriesContext(connection) as ctx:
                res = self.client_for(self.kitchen).get("/api/v1/orders/kds/")
            self.assertEqual(res.status_code, 200)
            return len(ctx.captured_queries)

        send_to_kitchen(tenant=self.tenant, order=self.order(self.biryani))
        few = poll()
        for _ in range(4):
            send_to_kitchen(tenant=self.tenant, order=self.order(self.biryani, self.porotta, self.tea))
        self.assertEqual(poll(), few)

    def test_kds_normal_minutes_helper_is_tenant_scoped(self):
        other = self.make_shop(f"{self.slug}y")
        order = self.order(self.biryani)
        foreign = MenuItem.objects.get(pk=other["biryani"].pk)
        MenuItem.objects.filter(pk=foreign.pk).update(cook_minutes=7)
        result = kds_normal_minutes(self.tenant, [Order.objects.prefetch_related("lines").get(pk=order.pk)])
        self.assertEqual(set(result), {self.biryani.id})
