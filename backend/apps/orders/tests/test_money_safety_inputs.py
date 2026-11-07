"""Slice 1 money safety: input checks and one open ticket per table."""
from decimal import Decimal

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.catalog.models import MenuItem
from apps.core.models import User
from apps.core.services import provision_trial_tenant
from apps.orders.services import create_order
from apps.tables.services import create_table


class MoneySafetyInputTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="safecafe", name="Safe Cafe", owner_email="o@safecafe.test", password="pass12345",
        )
        self.item = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        owner = User.objects.get(email="o@safecafe.test")
        token, _ = Token.objects.get_or_create(user=owner)
        self.client = APIClient()
        self.client.credentials(HTTP_X_TENANT_SLUG="safecafe", HTTP_AUTHORIZATION=f"Token {token.key}")

    def _add(self, order, qty):
        return self.client.post(
            f"/api/v1/orders/{order.id}/lines/",
            {"menu_item_id": str(self.item.id), "quantity": qty},
            format="json",
        )

    def test_zero_and_minus_quantity_refused(self):
        order = create_order(tenant=self.tenant, table_label="T1")
        for qty in ("0", "-2"):
            r = self._add(order, qty)
            self.assertEqual(r.status_code, 400, r.content)
            self.assertIn("more than 0", r.content.decode())
        self.assertIn(self._add(order, "1").status_code, (200, 201))

    def test_huge_quantity_refused(self):
        order = create_order(tenant=self.tenant, table_label="T1")
        self.assertEqual(self._add(order, "1000").status_code, 400)

    def test_long_table_label_is_400_not_500(self):
        r = self.client.post("/api/v1/orders/", {"table_label": "x" * 65}, format="json")
        self.assertEqual(r.status_code, 400, r.content)

    def test_second_open_ticket_on_a_table_refused(self):
        table = create_table(tenant=self.tenant, code="zz-41")
        first = self.client.post("/api/v1/orders/", {"table_id": str(table.id)}, format="json")
        self.assertEqual(first.status_code, 201, first.content)
        second = self.client.post("/api/v1/orders/", {"table_id": str(table.id)}, format="json")
        self.assertEqual(second.status_code, 400, second.content)
        self.assertIn("already has an open ticket", second.content.decode())

    def test_same_client_uuid_replay_still_returns_the_ticket(self):
        table = create_table(tenant=self.tenant, code="zz-51")
        body = {"table_id": str(table.id), "client_uuid": "3f0c2b1e-7c55-4d4f-9d0a-6a8c1f0e2b11"}
        a = self.client.post("/api/v1/orders/", body, format="json")
        b = self.client.post("/api/v1/orders/", body, format="json")
        self.assertIn(a.status_code, (200, 201))
        self.assertIn(b.status_code, (200, 201), b.content)
        self.assertEqual(a.json()["data"]["id"], b.json()["data"]["id"])
