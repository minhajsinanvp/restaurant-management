"""Superadmin sees each shop's print apps (print-jobs.md § Ops)."""
from __future__ import annotations

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.core.models import User
from apps.core.services import ensure_platform_tenant, provision_trial_tenant
from apps.printjobs.models import PrintAgent
from apps.printjobs.services import ONLINE_WINDOW_SECONDS


class OpsPrintersTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        platform = ensure_platform_tenant()
        ops = User.objects.create_superuser(
            email="ops@meelmate.test", password="ops-pass-12345", tenant=platform,
            login_name="opsuser",
        )
        self.ops_auth = {"HTTP_AUTHORIZATION": f"Token {Token.objects.create(user=ops).key}"}
        self.tenant = provision_trial_tenant(
            slug="opsprint", name="Ops Print", owner_email="owner@opsprint.test",
            password="pass12345",
        )
        self.other = provision_trial_tenant(
            slug="opsprint2", name="Ops Print 2", owner_email="owner@opsprint2.test",
            password="pass12345",
        )
        now = timezone.now()
        stale = now - timedelta(seconds=ONLINE_WINDOW_SECONDS + 60)
        PrintAgent.objects.create(
            tenant=self.tenant, agent_id="macbookair", last_seen=now, printer_status="online",
            meta={"printer_name": "BlueTooth Printer"}, agent_version="0.6.0",
        )
        PrintAgent.objects.create(
            tenant=self.tenant, agent_id="kitchen-pc", last_poll_at=now, printer_status="offline",
            meta={"printer_error": "USB printer not found"},
        )
        self.stale_seen = stale - timedelta(days=1)
        PrintAgent.objects.create(tenant=self.tenant, agent_id="cafe-main", last_seen=self.stale_seen)
        PrintAgent.objects.create(tenant=self.other, agent_id="elsewhere", last_seen=now)

    def test_shop_list_carries_printer_summary(self):
        res = self.client.get("/api/v1/ops/tenants/", **self.ops_auth)
        self.assertEqual(res.status_code, 200, res.content)
        rows = {r["slug"]: r for r in res.data["data"]}
        summary = rows["opsprint"]["print_agents_summary"]
        self.assertEqual(summary["total"], 3)
        self.assertEqual(summary["online"], 2)
        self.assertEqual(summary["printer_issues"], 1)
        self.assertIsNotNone(summary["last_seen"])
        self.assertEqual(rows["opsprint2"]["print_agents_summary"]["total"], 1)

    def test_shop_without_agents(self):
        PrintAgent.objects.filter(tenant=self.other).delete()
        res = self.client.get("/api/v1/ops/tenants/", **self.ops_auth)
        summary = {r["slug"]: r for r in res.data["data"]}["opsprint2"]["print_agents_summary"]
        self.assertEqual(
            summary,
            {
                "total": 0, "online": 0, "printer_issues": 0, "last_seen": None,
                "trouble": None, "setup_todo": None,
            },
        )

    def test_print_agents_lists_only_that_shop(self):
        res = self.client.get(f"/api/v1/ops/tenants/{self.tenant.id}/print-agents/", **self.ops_auth)
        self.assertEqual(res.status_code, 200, res.content)
        rows = {r["agent_id"]: r for r in res.data["data"]}
        self.assertEqual(set(rows), {"macbookair", "kitchen-pc", "cafe-main"})
        self.assertTrue(rows["macbookair"]["printer_online"])
        self.assertTrue(rows["kitchen-pc"]["is_online"])
        self.assertFalse(rows["kitchen-pc"]["printer_online"])
        self.assertEqual(rows["kitchen-pc"]["printer_error"], "USB printer not found")
        self.assertFalse(rows["cafe-main"]["is_online"])

    def test_shop_staff_cannot_use_ops_endpoint(self):
        owner = User.objects.get(email="owner@opsprint.test")
        res = self.client.get(
            f"/api/v1/ops/tenants/{self.tenant.id}/print-agents/",
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=owner).key}",
            HTTP_X_TENANT_SLUG="opsprint",
        )
        self.assertIn(res.status_code, (401, 403))
