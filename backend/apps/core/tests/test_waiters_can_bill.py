from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.catalog.models import MenuItem
from apps.core.models import User
from apps.core.services import provision_trial_tenant
from apps.orders.services import add_order_line, create_order


class WaitersCanBillTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="billperm",
            name="Bill Perm Cafe",
            owner_email="owner@billperm.test",
            password="pass12345",
        )
        self.owner = User.objects.get(email="owner@billperm.test")
        # Kerala demo seed already creates a "waiter" login for every new shop.
        self.waiter = User.objects.filter(
            tenant=self.tenant, login_name="waiter", role=User.Role.WAITER
        ).first() or User.objects.create_user(
            email="waiter@billperm.test",
            password="pass12345",
            tenant=self.tenant,
            role=User.Role.WAITER,
            login_name="waiter",
        )
        self.item = MenuItem.objects.for_tenant(self.tenant).first()
        self.client = APIClient()

    def _auth(self, user: User):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def _open_order(self):
        order = create_order(tenant=self.tenant, table_label="T1")
        add_order_line(
            tenant=self.tenant,
            order=order,
            menu_item=self.item,
            quantity=Decimal("1"),
        )
        return order

    def test_default_waiter_can_bill(self):
        self.assertTrue(self.tenant.waiters_can_bill)
        order = self._open_order()
        self._auth(self.waiter)
        res = self.client.post(
            f"/api/v1/orders/{order.id}/bill/",
            {},
            format="json",
            HTTP_X_TENANT_SLUG="billperm",
        )
        self.assertEqual(res.status_code, 200, res.data)

    def test_waiter_blocked_when_setting_off(self):
        self.tenant.waiters_can_bill = False
        self.tenant.save(update_fields=["waiters_can_bill"])
        order = self._open_order()
        self._auth(self.waiter)
        res = self.client.post(
            f"/api/v1/orders/{order.id}/bill/",
            {},
            format="json",
            HTTP_X_TENANT_SLUG="billperm",
        )
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.data["error"]["code"], "bill_forbidden")

    def test_owner_can_toggle_setting(self):
        self._auth(self.owner)
        res = self.client.patch(
            "/api/v1/tenant/settings/",
            {"waiters_can_bill": False},
            format="json",
            HTTP_X_TENANT_SLUG="billperm",
        )
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.data["data"]["waiters_can_bill"])
        self.tenant.refresh_from_db()
        self.assertFalse(self.tenant.waiters_can_bill)

    def test_waiter_cannot_toggle_setting(self):
        self._auth(self.waiter)
        res = self.client.patch(
            "/api/v1/tenant/settings/",
            {"waiters_can_bill": False},
            format="json",
            HTTP_X_TENANT_SLUG="billperm",
        )
        self.assertEqual(res.status_code, 403)
