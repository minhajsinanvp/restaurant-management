"""New audit rows (audit.md § New actions, 2026-10-30): ``auth.login`` / ``auth.logout``,
``order.create`` and ``order.kot`` — each written exactly once."""
from __future__ import annotations

import uuid
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.catalog.models import Category
from apps.catalog.services import create_menu_item
from apps.core.models import Tenant, User
from apps.core.services import provision_trial_tenant
from apps.orders.models import Order
from apps.tables.models import Table

D = Decimal


class NewActionsBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.shop = provision_trial_tenant(
            slug="actnew", name="New Rows", owner_email="owner@actnew.test", password="Owner-pass-123",
            preset="everything",
        )
        # A kitchen: KOTs print on send (kitchen_in_use).
        Tenant.objects.filter(pk=cls.shop.pk).update(print_kot_on_send=True)
        cls.owner = User.objects.get(tenant=cls.shop, email="owner@actnew.test")
        cls.cashier = User.objects.create_user(
            tenant=cls.shop, login_name="anu", password="Cash-pass-123", role=User.Role.CASHIER
        )
        category = Category.objects.for_tenant(cls.shop).order_by("sort_order").first()
        cls.tea = create_menu_item(tenant=cls.shop, category=category, name="AN Tea", base_price=D("12.00"))
        cls.vada = create_menu_item(tenant=cls.shop, category=category, name="AN Vada", base_price=D("15.00"))
        cls.table = Table.objects.create(tenant=cls.shop, code="t4", name="T4")
        cls.table2 = Table.objects.create(tenant=cls.shop, code="t5", name="T5")

    def setUp(self):
        cache.clear()
        self.api = APIClient()
        self.api.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=self.cashier)[0].key}",
            HTTP_X_TENANT_SLUG=self.shop.slug,
        )

    def rows(self, action: str):
        return AuditLog.objects.filter(tenant=self.shop, action=action).order_by("created_at")

    def post(self, url, body=None, expect=(200, 201)):
        res = self.api.post(url, body or {}, format="json")
        self.assertIn(res.status_code, expect if isinstance(expect, tuple) else (expect,), res.content)
        return res.json().get("data")

    def add_line(self, order_id, item=None, qty="1"):
        return self.post(f"/api/v1/orders/{order_id}/lines/",
                         {"menu_item_id": str((item or self.tea).id), "quantity": qty})


class OrderRowsTests(NewActionsBase):
    def test_pos_order_create_once_even_on_replay(self):
        key = str(uuid.uuid4())
        first = self.post("/api/v1/orders/", {"table_id": str(self.table.id), "client_uuid": key})
        again = self.post("/api/v1/orders/", {"table_id": str(self.table.id), "client_uuid": key})
        self.assertEqual(first["id"], again["id"])
        (row,) = self.rows("order.create")
        self.assertEqual(row.actor, self.cashier)
        self.assertEqual(row.object_id, first["id"])
        self.assertEqual(row.payload, {"number": first["number"], "table": "t4", "parcel": False,
                                       "quick_bill": False})
        self.post("/api/v1/orders/", {"table_label": ""})
        takeaway = self.rows("order.create").last()
        self.assertEqual(takeaway.payload["table"], "")
        self.assertTrue(takeaway.payload["parcel"])

    def test_send_and_add_on_kot(self):
        order = self.post("/api/v1/orders/", {"table_id": str(self.table.id)})
        self.add_line(order["id"])
        self.add_line(order["id"], self.vada, "2")
        self.post(f"/api/v1/orders/{order['id']}/send-kitchen/")
        (first,) = self.rows("order.kot")
        self.assertEqual(first.actor, self.cashier)
        self.assertEqual(first.payload["order_id"], order["id"])
        self.assertEqual(first.payload["table"], "t4")
        self.assertFalse(first.payload["add_on"])
        self.assertEqual(sorted(ln["name"] for ln in first.payload["lines"]), ["AN Tea", "AN Vada"])
        self.add_line(order["id"])
        self.post(f"/api/v1/orders/{order['id']}/send-kitchen/")
        second = self.rows("order.kot").last()
        self.assertTrue(second.payload["add_on"])
        self.assertEqual(len(second.payload["lines"]), 1)
        # Nothing pending: refused, no row.
        self.post(f"/api/v1/orders/{order['id']}/send-kitchen/", expect=400)
        self.assertEqual(self.rows("order.kot").count(), 2)

    def test_quick_sale_quick_add_and_replay(self):
        key = str(uuid.uuid4())
        body = {"action": "bill", "client_uuid": key, "table_label": "",
                "lines": [{"menu_item_id": str(self.tea.id), "quantity": "2"}]}
        sale = self.post("/api/v1/orders/quick-sale/", body)
        self.post("/api/v1/orders/quick-sale/", body)  # replay
        (created,) = self.rows("order.create")
        self.assertTrue(created.payload["quick_bill"])
        self.assertEqual(created.object_id, sale["order"]["id"])
        (kot,) = self.rows("order.kot")
        self.assertFalse(kot.payload["add_on"])
        self.assertEqual(kot.payload["lines"][0]["quantity"], "2.000")
        self.post(f"/api/v1/orders/{sale['order']['id']}/quick-add/",
                  {"lines": [{"menu_item_id": str(self.vada.id), "quantity": "1"}]})
        add = self.rows("order.kot").last()
        self.assertTrue(add.payload["add_on"])
        self.assertEqual([ln["name"] for ln in add.payload["lines"]], ["AN Vada"])
        self.assertEqual(self.rows("order.create").count(), 1)

    def test_checkout_fires_and_logs(self):
        order = self.post("/api/v1/orders/", {"table_id": str(self.table.id)})
        self.add_line(order["id"])
        total = self.api.get(f"/api/v1/orders/{order['id']}/bill-preview/").json()["data"]["total"]
        self.post(f"/api/v1/orders/{order['id']}/checkout/",
                  {"action": "pay", "payment": {"method": "cash"}, "expected_total": total})
        (kot,) = self.rows("order.kot")
        self.assertEqual(kot.payload["order_id"], order["id"])

    def test_table_move_split_logs_no_order_create(self):
        order = self.post("/api/v1/orders/", {"table_id": str(self.table.id)})
        line = self.add_line(order["id"])
        self.add_line(order["id"], self.vada)
        self.api.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=self.owner)[0].key}",
            HTTP_X_TENANT_SLUG=self.shop.slug,
        )
        self.post(f"/api/v1/orders/{order['id']}/move-lines/",
                  {"line_ids": [line["lines"][0]["id"] if "lines" in line else line["id"]],
                   "to_table_id": str(self.table2.id)})
        self.assertEqual(Order.objects.filter(tenant=self.shop).count(), 2)
        self.assertEqual(self.rows("order.create").count(), 1)

    def test_service_calls_without_audit_write_nothing(self):
        from apps.orders.services import add_order_line, create_order, send_to_kitchen

        order = create_order(tenant=self.shop, table_label="X")
        add_order_line(tenant=self.shop, order=order, menu_item=self.tea, quantity=D("1"))
        send_to_kitchen(tenant=self.shop, order=order)
        self.assertFalse(AuditLog.objects.filter(action__in=["order.create", "order.kot"]).exists())


class SignInRowsTests(NewActionsBase):
    def login(self, device: str):
        res = APIClient().post(
            "/api/v1/auth/login/",
            {"username": "anu", "password": "Cash-pass-123", "device_name": device},
            format="json", HTTP_X_TENANT_SLUG=self.shop.slug,
        )
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()["data"]["token"]

    def test_login_new_device_rule_and_logout(self):
        token = self.login("Counter PC")
        self.login("Counter PC")
        self.login("Kitchen tablet")
        rows = list(self.rows("auth.login"))
        self.assertEqual([r.payload for r in rows], [
            {"device": "Counter PC", "new_device": False},  # first logged sign-in: never new
            {"device": "Counter PC", "new_device": False},
            {"device": "Kitchen tablet", "new_device": True},
        ])
        self.assertTrue(all(r.actor_id == self.cashier.id for r in rows))
        # A failed sign-in writes nothing.
        res = APIClient().post("/api/v1/auth/login/", {"username": "anu", "password": "wrong"},
                               format="json", HTTP_X_TENANT_SLUG=self.shop.slug)
        self.assertEqual(res.status_code, 401)
        self.assertEqual(self.rows("auth.login").count(), 3)

        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {token}", HTTP_X_TENANT_SLUG=self.shop.slug)
        self.assertEqual(client.post("/api/v1/auth/logout/").status_code, 200)
        (out,) = self.rows("auth.logout")
        self.assertEqual(out.payload, {"device": "Counter PC"})
        self.assertEqual(out.actor, self.cashier)
