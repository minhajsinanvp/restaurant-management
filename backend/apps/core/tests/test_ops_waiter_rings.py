"""Superadmin → shop → Waiter rings (waiter-rings.md § 1): three rings, each on / off with its
own minutes, platform superuser only, audited."""
from __future__ import annotations

from django.core.cache import cache
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.core.models import User
from apps.core.services import ensure_platform_tenant
from apps.fiscal.tests.base import FiscalFixture

DEFAULTS = {
    "ring_food_on": False,
    "ring_food_minutes": 15,
    "ring_table_on": False,
    "ring_table_minutes": 20,
    "ring_parcel_on": False,
    "ring_parcel_minutes": 20,
}


class OpsWaiterRingsTests(FiscalFixture, TestCase):
    slug = "ringopscafe"

    def setUp(self):
        cache.clear()
        self.make_shop()
        ops = User.objects.create_superuser(
            email="ops@rings.test", password="ops-pass-12345", tenant=ensure_platform_tenant(),
            login_name="opsrings",
        )
        self.ops = APIClient()
        self.ops.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=ops).key}")
        self.url = f"/api/v1/ops/tenants/{self.tenant.id}/waiter-rings/"

    def test_defaults_all_off(self):
        res = self.ops.get(self.url)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"], DEFAULTS)

    def test_patch_saves_and_audits_changed_fields_only(self):
        body = {"ring_parcel_on": True, "ring_parcel_minutes": 25, "ring_food_minutes": 15}
        res = self.ops.patch(self.url, body, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"], {**DEFAULTS, "ring_parcel_on": True, "ring_parcel_minutes": 25})
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.ring_parcel_on)
        self.assertEqual(self.tenant.ring_parcel_minutes, 25)
        log = AuditLog.objects.get(tenant=self.tenant, action="tenant.settings.update")
        self.assertEqual(log.payload["changed"], ["ring_parcel_on", "ring_parcel_minutes"])
        self.assertEqual(log.payload["before"], {"ring_parcel_on": False, "ring_parcel_minutes": 20})
        # the same values again: no second audit row
        self.assertEqual(self.ops.patch(self.url, body, format="json").status_code, 200)
        self.assertEqual(
            AuditLog.objects.filter(tenant=self.tenant, action="tenant.settings.update").count(), 1
        )

    def test_bad_values_are_refused(self):
        cases = (
            ({}, "ring_food_on"),
            ({"ring_food_on": "yes"}, "ring_food_on"),
            ({"ring_table_on": 1}, "ring_table_on"),
            ({"ring_food_minutes": 0}, "ring_food_minutes"),
            ({"ring_food_minutes": 181}, "ring_food_minutes"),
            ({"ring_parcel_minutes": 12.5}, "ring_parcel_minutes"),
            ({"ring_parcel_minutes": "20"}, "ring_parcel_minutes"),
            ({"ring_table_minutes": True}, "ring_table_minutes"),
        )
        for body, field in cases:
            with self.subTest(body=body):
                res = self.ops.patch(self.url, body, format="json")
                self.assertEqual(res.status_code, 400, (body, res.content))
                self.assertEqual(res.data["error"]["code"], "validation_error")
                self.assertIn(field, res.data["error"]["details"])
        self.assertEqual(self.ops.get(self.url).data["data"], DEFAULTS)

    def test_shop_staff_cannot_use_it(self):
        owner = self.client_for(self.owner)
        self.assertEqual(owner.get(self.url).status_code, 403)
        self.assertEqual(owner.patch(self.url, {"ring_food_on": True}, format="json").status_code, 403)
        self.tenant.refresh_from_db()
        self.assertFalse(self.tenant.ring_food_on)
