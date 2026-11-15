"""Superadmin → shop → POS screen (quick-bill.md § Short codes and top sellers): the ★ Top
sellers switch per shop, platform superuser only, audited."""
from __future__ import annotations

from django.core.cache import cache
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.core.models import User
from apps.core.services import ensure_platform_tenant
from apps.fiscal.tests.base import FiscalFixture


class OpsPosScreenTests(FiscalFixture, TestCase):
    slug = "screencafe"

    def setUp(self):
        cache.clear()
        self.make_shop()
        ops = User.objects.create_superuser(
            email="ops@screen.test", password="ops-pass-12345", tenant=ensure_platform_tenant(),
            login_name="opsscreen",
        )
        self.ops = APIClient()
        self.ops.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=ops).key}")
        self.url = f"/api/v1/ops/tenants/{self.tenant.id}/pos-screen/"

    def test_default_on(self):
        res = self.ops.get(self.url)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"], {"pos_top_sellers": True, "staff_app_attendance": False, "day_end_hour": 5})

    def test_switch_off_saves_audits_and_empties_top_sellers(self):
        res = self.ops.patch(self.url, {"pos_top_sellers": False}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"], {"pos_top_sellers": False, "staff_app_attendance": False, "day_end_hour": 5})
        self.tenant.refresh_from_db()
        self.assertFalse(self.tenant.pos_top_sellers)
        log = AuditLog.objects.get(tenant=self.tenant, action="tenant.settings.update")
        self.assertEqual(log.payload["before"], {"pos_top_sellers": True})
        self.assertEqual(log.payload["after"], {"pos_top_sellers": False})
        self.assertEqual(log.payload["changed"], ["pos_top_sellers"])

        self.closed_bill()
        top = self.client_for(self.owner).get("/api/v1/catalog/items/top/")
        self.assertEqual(top.status_code, 200, top.content)
        self.assertEqual(top.data["data"], [])

        # the same value again changes nothing and writes no second audit row
        self.assertEqual(self.ops.patch(self.url, {"pos_top_sellers": False}, format="json").status_code, 200)
        self.assertEqual(
            AuditLog.objects.filter(tenant=self.tenant, action="tenant.settings.update").count(), 1
        )

        # back on → the shop's sales show again
        self.assertEqual(self.ops.patch(self.url, {"pos_top_sellers": True}, format="json").status_code, 200)
        top = self.client_for(self.owner).get("/api/v1/catalog/items/top/")
        self.assertEqual(len(top.data["data"]), 1)

    def test_staff_app_attendance_switch(self):
        """staff-shifts.md § Shop switch: off by default, on → saved and audited alone."""
        res = self.ops.patch(self.url, {"staff_app_attendance": True}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"], {"pos_top_sellers": True, "staff_app_attendance": True, "day_end_hour": 5})
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.staff_app_attendance)
        log = AuditLog.objects.get(tenant=self.tenant, action="tenant.settings.update")
        self.assertEqual(log.payload["changed"], ["staff_app_attendance"])
        bad = self.ops.patch(self.url, {"staff_app_attendance": "yes"}, format="json")
        self.assertEqual(bad.status_code, 400)
        self.assertIn("staff_app_attendance", bad.data["error"]["details"])

    def test_bad_values_are_refused(self):
        for body in ({"pos_top_sellers": "no"}, {"pos_top_sellers": 0}, {"pos_top_sellers": None}, {}):
            with self.subTest(body=body):
                res = self.ops.patch(self.url, body, format="json")
                self.assertEqual(res.status_code, 400, (body, res.content))
                self.assertEqual(res.data["error"]["code"], "validation_error")
                self.assertIn("pos_top_sellers", res.data["error"]["details"])
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.pos_top_sellers)

    def test_shop_staff_cannot_use_it(self):
        owner = self.client_for(self.owner)
        self.assertEqual(owner.get(self.url).status_code, 403)
        self.assertEqual(owner.patch(self.url, {"pos_top_sellers": False}, format="json").status_code, 403)
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.pos_top_sellers)
