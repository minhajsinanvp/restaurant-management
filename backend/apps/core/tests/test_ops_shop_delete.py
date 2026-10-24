"""Superadmin shop status audit + safe shop delete — docs/v2/types/ops-admin.md."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.models import Invoice
from apps.catalog.models import Category, MenuItem
from apps.catalog.services import create_menu_item
from apps.cashdesk.services import open_session
from apps.core.models import Branch, Plan, TaxProfile, Tenant, User
from apps.core.services import ensure_platform_tenant, provision_trial_tenant
from apps.core.shop_delete import delete_order
from apps.fiscal.models import CreditNote
from apps.orders.models import Order, OrderLine

D = Decimal


class OpsShopDeleteTests(TestCase):
    def setUp(self):
        self.platform = ensure_platform_tenant()
        self.ops = User.objects.create_superuser(
            email="meelmate@meelmate.in",
            password="ops-pass-12345",
            tenant=self.platform,
            login_name="meelmate",
        )
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.ops).key}")
        self.shop = self._shop("delcafe")
        self.other = self._shop("keepcafe")

    # --- helpers -----------------------------------------------------------------

    def _shop(self, slug: str, *, seed: bool = True) -> Tenant:
        return provision_trial_tenant(
            slug=slug,
            name=f"{slug} cafe",
            owner_email=f"owner@{slug}.test",
            password="pass12345",
            features={"billing.pos", "hardware.print"},
            seed_demo=seed,
        )

    def _url(self, tenant: Tenant) -> str:
        return f"/api/v1/ops/tenants/{tenant.id}/"

    def _set_status(self, tenant: Tenant, value: str):
        return self.client.patch(self._url(tenant), {"status": value}, format="json")

    def _delete(self, tenant: Tenant, confirm: str | None = None):
        return self.client.delete(
            self._url(tenant), {"confirm_slug": tenant.slug if confirm is None else confirm}, format="json"
        )

    def _quick_sale(self, tenant: Tenant, action: str):
        owner = User.objects.get(email=f"owner@{tenant.slug}.test")
        category = Category.objects.for_tenant(tenant).order_by("sort_order").first()
        item = create_menu_item(
            tenant=tenant,
            category=category,
            name=f"Tea {action}",
            base_price=D("12.00"),
            tax_profile=TaxProfile.objects.for_tenant(tenant).get(code="gst_5"),
        )
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=owner)[0].key}",
            HTTP_X_TENANT_SLUG=tenant.slug,
        )
        body = {"action": action, "lines": [{"menu_item_id": str(item.id), "quantity": "2"}]}
        if action == "pay":
            body["payment"] = {"method": "cash"}
        res = client.post("/api/v1/orders/quick-sale/", body, format="json")
        self.assertEqual(res.status_code, 201, res.content)

    def _rows_left(self, tenant_id) -> dict[str, int]:
        left = {}
        for model, field in delete_order():
            n = model._base_manager.filter(**{f"{field}_id": tenant_id}).count()
            if n:
                left[model._meta.label] = n
        return left

    # --- status audit --------------------------------------------------------------

    def test_status_change_is_audited_once(self):
        res = self._set_status(self.shop, "suspended")
        self.assertEqual(res.status_code, 200, res.content)
        row = AuditLog.objects.get(action="tenant.status.update")
        self.assertEqual(row.tenant_id, self.shop.id)
        self.assertEqual(row.actor_id, self.ops.id)
        self.assertEqual(row.payload, {"before": "trial", "after": "suspended"})

        self.assertEqual(self._set_status(self.shop, "suspended").status_code, 200)
        self.client.patch(self._url(self.shop), {"name": "Renamed"}, format="json")
        self.assertEqual(AuditLog.objects.filter(action="tenant.status.update").count(), 1)

    # --- delete: guards ------------------------------------------------------------

    def test_delete_needs_suspended_shop(self):
        res = self._delete(self.shop)
        self.assertEqual(res.status_code, 409, res.content)
        self.assertEqual(res.data["error"]["code"], "shop_not_suspended")
        self.assertTrue(Tenant.objects.filter(pk=self.shop.pk).exists())

    def test_delete_needs_exact_shop_code(self):
        self._set_status(self.shop, "suspended")
        res = self._delete(self.shop, confirm="keepcafe")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertTrue(Tenant.objects.filter(pk=self.shop.pk).exists())

    def test_closed_bill_blocks_delete(self):
        self._quick_sale(self.shop, "pay")
        self._set_status(self.shop, "suspended")
        res = self._delete(self.shop)
        self.assertEqual(res.status_code, 409, res.content)
        self.assertEqual(res.data["error"]["code"], "shop_has_bills")
        self.assertTrue(Invoice.objects.filter(tenant=self.shop, status=Invoice.Status.CLOSED).exists())
        rows = {r["id"]: r for r in self.client.get("/api/v1/ops/tenants/").data["data"]}
        self.assertEqual(rows[str(self.shop.id)]["delete_blocked"], "shop_has_bills")
        self.assertEqual(rows[str(self.other.id)]["delete_blocked"], "shop_not_suspended")

    def test_platform_staff_blocks_delete(self):
        User.objects.create_superuser(
            email="ops2@meelmate.in", password="ops-pass-12345", tenant=self.shop, login_name="ops2"
        )
        self._set_status(self.shop, "suspended")
        res = self._delete(self.shop)
        self.assertEqual(res.status_code, 409, res.content)
        self.assertEqual(res.data["error"]["code"], "shop_has_platform_staff")

    def test_platform_tenant_and_shop_owner_cannot_delete(self):
        self.assertEqual(self._delete(self.platform).status_code, 400)
        owner = User.objects.get(email="owner@delcafe.test")
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=owner).key}")
        res = client.delete(self._url(self.shop), {"confirm_slug": "delcafe"}, format="json")
        self.assertEqual(res.status_code, 403)
        self.assertTrue(Tenant.objects.filter(pk=self.shop.pk).exists())

    # --- delete: happy path --------------------------------------------------------

    def test_delete_removes_every_row_and_keeps_other_shop(self):
        shop_id = self.shop.id
        plan_id = self.shop.plan_id
        self._quick_sale(self.shop, "bill")  # open bill, never closed
        self._quick_sale(self.shop, "hold")  # order with no bill
        open_session(
            tenant=self.shop,
            branch=Branch.objects.filter(tenant=self.shop).first(),
            user=User.objects.get(email="owner@delcafe.test"),
            opening_float=D("500"),
        )
        media = Path(settings.MEDIA_ROOT) / "catalog" / str(shop_id)
        media.mkdir(parents=True, exist_ok=True)
        (media / "x.jpg").write_bytes(b"img")
        other_before = self._rows_left(self.other.id)
        owner_login = User.objects.get(email="owner@delcafe.test").login_name
        self.assertTrue(OrderLine.objects.filter(tenant=self.shop).exists())

        self._set_status(self.shop, "suspended")
        with self.captureOnCommitCallbacks(execute=True):
            res = self._delete(self.shop)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"], {"id": str(shop_id), "slug": "delcafe", "deleted": True})

        self.assertFalse(Tenant.objects.filter(pk=shop_id).exists())
        self.assertEqual(self._rows_left(shop_id), {})
        self.assertFalse(Plan.objects.filter(pk=plan_id).exists())
        self.assertFalse(media.exists())
        self.assertEqual(self._rows_left(self.other.id), other_before)
        self.assertTrue(User.objects.filter(pk=self.ops.pk).exists())

        row = AuditLog.objects.get(action="tenant.delete")
        self.assertIsNone(row.tenant_id)
        self.assertEqual(row.actor_id, self.ops.id)
        self.assertEqual(row.object_id, str(shop_id))
        self.assertEqual(row.payload["slug"], "delcafe")
        self.assertEqual(row.payload["owner_username"], owner_login)
        self.assertGreater(row.payload["deleted"]["orders.Order"], 0)
        self.assertGreater(row.payload["deleted"]["catalog.MenuItem"], 0)
        # The suspend row stays, detached from the deleted shop.
        status_row = AuditLog.objects.get(action="tenant.status.update")
        self.assertIsNone(status_row.tenant_id)

        # The shop code is free again.
        self.assertIsNotNone(self._shop("delcafe", seed=False).pk)

    def test_delete_order_runs_protectors_first(self):
        order = [m for m, _ in delete_order()]
        pos = {m: i for i, m in enumerate(order)}
        self.assertLess(pos[OrderLine], pos[MenuItem])
        self.assertLess(pos[MenuItem], pos[Category])
        self.assertLess(pos[CreditNote], pos[Invoice])
        self.assertLess(pos[Order], pos[Branch])
        self.assertIn(User, pos)
