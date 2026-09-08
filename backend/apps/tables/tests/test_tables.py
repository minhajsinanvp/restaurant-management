from __future__ import annotations

from django.test import TestCase
from rest_framework.test import APIClient

from apps.core.services import provision_trial_tenant
from apps.orders.models import Order
from apps.orders.services import create_invoice_from_order, create_order
from apps.catalog.models import MenuItem
from apps.orders.services import add_order_line
from decimal import Decimal
from apps.tables.models import Table
from apps.tables.services import create_table


class TablesTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="tblcafe",
            name="Tbl Cafe",
            owner_email="owner@tblcafe.test",
            password="pass12345",
        )
        self.client = APIClient()
        self.t5 = create_table(tenant=self.tenant, code="T5", name="Window 5", capacity=4)

    def test_list_and_floor(self):
        res = self.client.get("/api/v1/tables/", HTTP_X_TENANT_SLUG="tblcafe")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"][0]["code"], "T5")

        floor = self.client.get("/api/v1/tables/floor/", HTTP_X_TENANT_SLUG="tblcafe")
        self.assertEqual(floor.status_code, 200)
        self.assertIsNone(floor.data["data"][0]["current_order_id"])

    def test_order_occupies_and_bill_frees(self):
        order = create_order(tenant=self.tenant, table=self.t5)
        self.t5.refresh_from_db()
        self.assertEqual(self.t5.status, Table.Status.OCCUPIED)
        self.assertEqual(order.table_label, "T5")

        floor = self.client.get("/api/v1/tables/floor/", HTTP_X_TENANT_SLUG="tblcafe")
        self.assertEqual(floor.data["data"][0]["current_order_number"], order.number)

        biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        add_order_line(
            tenant=self.tenant, order=order, menu_item=biryani, quantity=Decimal("1")
        )
        create_invoice_from_order(tenant=self.tenant, order=order)
        self.t5.refresh_from_db()
        self.assertEqual(self.t5.status, Table.Status.FREE)

    def test_update_and_soft_delete(self):
        from django.contrib.auth import get_user_model
        from rest_framework.authtoken.models import Token

        User = get_user_model()
        owner = User.objects.get(email="owner@tblcafe.test")
        token = Token.objects.create(user=owner)
        auth = {
            "HTTP_X_TENANT_SLUG": "tblcafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }

        patch = self.client.patch(
            f"/api/v1/tables/{self.t5.id}/",
            {"name": "Corner 5", "capacity": 6},
            format="json",
            **auth,
        )
        self.assertEqual(patch.status_code, 200)
        self.assertEqual(patch.data["data"]["name"], "Corner 5")
        self.assertEqual(patch.data["data"]["capacity"], 6)

        delete = self.client.delete(f"/api/v1/tables/{self.t5.id}/", **auth)
        self.assertEqual(delete.status_code, 200)
        self.assertFalse(delete.data["data"]["is_active"])

        listed = self.client.get("/api/v1/tables/", HTTP_X_TENANT_SLUG="tblcafe")
        codes = {t["code"] for t in listed.data["data"]}
        self.assertNotIn("T5", codes)

        # recreate same code reactivates
        again = self.client.post(
            "/api/v1/tables/",
            {"code": "T5", "name": "Window 5", "capacity": 4},
            format="json",
            **auth,
        )
        self.assertEqual(again.status_code, 201)
        self.assertTrue(again.data["data"]["is_active"])
        self.assertEqual(again.data["data"]["id"], str(self.t5.id))

    def test_cannot_remove_occupied(self):
        from django.contrib.auth import get_user_model
        from rest_framework.authtoken.models import Token

        User = get_user_model()
        owner = User.objects.get(email="owner@tblcafe.test")
        token, _ = Token.objects.get_or_create(user=owner)
        auth = {
            "HTTP_X_TENANT_SLUG": "tblcafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }
        create_order(tenant=self.tenant, table=self.t5)
        res = self.client.delete(f"/api/v1/tables/{self.t5.id}/", **auth)
        self.assertEqual(res.status_code, 400)
        self.assertIn("open ticket", res.data["error"]["message"].lower())
