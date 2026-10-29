"""Superadmin → shop → Printer → Bill look (receipt.md § Bill looks): the look, the MeelMate
line, the Scan to pay QR and the waiter name switches per shop, platform superuser only,
audited."""
from __future__ import annotations

from django.core.cache import cache
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.receipt import BRAND_LINE, build_receipt
from apps.core.models import User
from apps.core.services import ensure_platform_tenant
from apps.fiscal.tests.base import FiscalFixture


class OpsBillLookTests(FiscalFixture, TestCase):
    slug = "lookcafe"

    def setUp(self):
        cache.clear()
        self.make_shop()
        ops = User.objects.create_superuser(
            email="ops@looks.test", password="ops-pass-12345", tenant=ensure_platform_tenant(),
            login_name="opslooks",
        )
        self.ops = APIClient()
        self.ops.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=ops).key}")
        self.url = f"/api/v1/ops/tenants/{self.tenant.id}/bill-look/"

    def test_defaults(self):
        res = self.ops.get(self.url)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(
            res.data["data"],
            {
                "bill_look": "classic", "bill_brand_line": True, "bill_upi_qr": False,
                "bill_waiter_name": False,
            },
        )

    def test_patch_saves_audits_and_reaches_the_bill(self):
        res = self.ops.patch(
            self.url, {"bill_look": "khamang", "bill_brand_line": False}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(
            res.data["data"],
            {
                "bill_look": "khamang", "bill_brand_line": False, "bill_upi_qr": False,
                "bill_waiter_name": False,
            },
        )
        self.tenant.refresh_from_db()
        self.assertEqual((self.tenant.bill_look, self.tenant.bill_brand_line), ("khamang", False))
        log = AuditLog.objects.get(tenant=self.tenant, action="tenant.settings.update")
        self.assertEqual(log.payload["before"], {"bill_look": "classic", "bill_brand_line": True})
        self.assertEqual(log.payload["after"], {"bill_look": "khamang", "bill_brand_line": False})
        self.assertEqual(sorted(log.payload["changed"]), ["bill_brand_line", "bill_look"])

        receipt = build_receipt(tenant=self.tenant, invoice=self.closed_bill())
        self.assertEqual((receipt["bill_look"], receipt["brand_line"]), ("khamang", ""))

        # the same values again change nothing and write no second audit row
        res = self.ops.patch(self.url, {"bill_look": "khamang"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(
            AuditLog.objects.filter(tenant=self.tenant, action="tenant.settings.update").count(), 1
        )

    def test_qr_switch(self):
        res = self.ops.patch(self.url, {"bill_upi_qr": True}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.bill_upi_qr)
        self.assertEqual(self.tenant.bill_look, "classic")  # untouched
        self.assertEqual(build_receipt(tenant=self.tenant, invoice=self.closed_bill())["brand_line"], BRAND_LINE)

    def test_waiter_name_switch(self):
        res = self.ops.patch(self.url, {"bill_waiter_name": True}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIs(res.data["data"]["bill_waiter_name"], True)
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.bill_waiter_name)
        self.assertEqual((self.tenant.bill_look, self.tenant.bill_brand_line), ("classic", True))
        log = AuditLog.objects.get(tenant=self.tenant, action="tenant.settings.update")
        self.assertEqual(log.payload["before"], {"bill_waiter_name": False})
        self.assertEqual(log.payload["after"], {"bill_waiter_name": True})
        self.assertIs(self.ops.get(self.url).data["data"]["bill_waiter_name"], True)
        # The bill's order was taken by nobody recorded → still no waiter line.
        self.assertEqual(
            build_receipt(tenant=self.tenant, invoice=self.closed_bill())["waiter_name"], ""
        )

    def test_bad_values_are_refused(self):
        for body, field in (
            ({"bill_look": "fancy"}, "bill_look"),
            ({"bill_look": None}, "bill_look"),
            ({"bill_brand_line": "yes"}, "bill_brand_line"),
            ({"bill_upi_qr": 1}, "bill_upi_qr"),
            ({"bill_waiter_name": "yes"}, "bill_waiter_name"),
            ({"bill_waiter_name": None}, "bill_waiter_name"),
            ({"bill_look": "classic", "bill_waiter_name": 0}, "bill_waiter_name"),
            ({}, "bill_look"),
        ):
            with self.subTest(body=body):
                res = self.ops.patch(self.url, body, format="json")
                self.assertEqual(res.status_code, 400, (body, res.content))
                self.assertEqual(res.data["error"]["code"], "validation_error")
                self.assertIn(field, res.data["error"]["details"])
        self.tenant.refresh_from_db()
        self.assertEqual(
            (
                self.tenant.bill_look, self.tenant.bill_brand_line, self.tenant.bill_upi_qr,
                self.tenant.bill_waiter_name,
            ),
            ("classic", True, False, False),
        )

    def test_shop_staff_cannot_use_it(self):
        owner = self.client_for(self.owner)
        self.assertEqual(owner.get(self.url).status_code, 403)
        self.assertEqual(owner.patch(self.url, {"bill_look": "khamang"}, format="json").status_code, 403)
        self.assertEqual(
            owner.patch(self.url, {"bill_waiter_name": True}, format="json").status_code, 403
        )
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.bill_look, "classic")
        self.assertFalse(self.tenant.bill_waiter_name)
