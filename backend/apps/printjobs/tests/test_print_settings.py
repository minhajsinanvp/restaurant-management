"""Shop print switches (print-jobs.md § API, § Triggers, § Printer map).

Since 2026-10-18 the shop only reads ``/print-jobs/settings/``; the switches and timeout come
from the superadmin printer map (``PUT /ops/tenants/<id>/printer-map/``).
"""
from __future__ import annotations

from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.core.models import User
from apps.core.services import ensure_platform_tenant, provision_trial_tenant
from apps.printjobs.models import PrintAgent

URL = "/api/v1/print-jobs/settings/"


class PrintSwitchesTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="switchcafe", name="Switch Cafe", owner_email="owner@switchcafe.test",
            password="pass12345",
        )
        self.owner_tok = Token.objects.create(
            user=User.objects.get(email="owner@switchcafe.test")
        ).key
        cashier = User.objects.create_user(
            tenant=self.tenant, login_name="cash1", password="pass12345", role="cashier"
        )
        self.cash_tok = Token.objects.create(user=cashier).key
        self.client = APIClient()
        ops = User.objects.create_superuser(
            email="ops@switchcafe.test", password="ops-pass-12345",
            tenant=ensure_platform_tenant(), login_name="opsswitch",
        )
        self.ops = APIClient()
        self.ops.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=ops).key}")
        self.counter = PrintAgent.objects.create(
            tenant=self.tenant, agent_id="counter-pc", last_seen=timezone.now()
        )

    def auth(self, token):
        return {"HTTP_X_TENANT_SLUG": "switchcafe", "HTTP_AUTHORIZATION": f"Token {token}"}

    def patch(self, body, token=None):
        return self.client.patch(URL, body, format="json", **self.auth(token or self.owner_tok))

    def put_map(self, printers, **extra):
        res = self.ops.put(
            f"/api/v1/ops/tenants/{self.tenant.id}/printer-map/",
            {"printers": printers, **extra},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        return res

    def test_get_exposes_both_switches_on_by_default(self):
        res = self.client.get(URL, **self.auth(self.cash_tok))
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data["data"]["print_bill_on_close"])
        self.assertTrue(res.data["data"]["print_kot_on_send"])

    def test_shop_patch_is_managed_by_support(self):
        for token in (self.owner_tok, self.cash_tok):
            for body in ({"print_kot_on_send": False}, {"print_job_timeout_seconds": 60}, {}):
                with self.subTest(body=body):
                    res = self.patch(body, token=token)
                    self.assertEqual(res.status_code, 403)
                    self.assertEqual(res.data["error"]["code"], "managed_by_support")
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.print_kot_on_send)
        self.assertEqual(self.tenant.print_job_timeout_seconds, 15)
        self.assertFalse(AuditLog.objects.filter(tenant=self.tenant, action="print.settings.update").exists())

    def test_bills_only_counter_comes_from_the_map(self):
        # The old "owner turns KOT off, bills stay on" case: superadmin ticks Bills only.
        self.put_map(
            [{"id": str(self.counter.id), "bills": True, "kot": False, "cash_drawer": False}],
            print_job_timeout_seconds=9999,
        )
        data = self.client.get(URL, **self.auth(self.owner_tok)).data["data"]
        self.assertTrue(data["print_bill_on_close"])
        self.assertFalse(data["print_kot_on_send"])
        self.assertEqual(data["print_job_timeout_seconds"], 600)  # clamped
        self.tenant.refresh_from_db()
        self.assertFalse(self.tenant.print_kot_on_send)
        self.assertTrue(self.tenant.print_bill_on_close)
        row = AuditLog.objects.get(tenant=self.tenant, action="print.map.update")
        self.assertEqual(row.object_type, "tenant")
        self.assertEqual(row.payload["after"], {"counter-pc": ["bills"]})
        self.assertFalse(row.payload["print_kot_on_send"])

    def test_nothing_ticked_turns_both_switches_off(self):
        self.put_map([])
        data = self.client.get(URL, **self.auth(self.cash_tok)).data["data"]
        self.assertFalse(data["print_bill_on_close"])
        self.assertFalse(data["print_kot_on_send"])
