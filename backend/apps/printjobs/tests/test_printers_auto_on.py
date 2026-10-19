"""Printers module switches on when a new print app registers (plan-modules.md § Auto-on)."""
from __future__ import annotations

from django.test import TestCase
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.core.services import (
    list_tenant_feature_keys,
    provision_trial_tenant,
    set_tenant_features,
)
from apps.printjobs.tokens import ensure_print_agent_token

HEARTBEAT = "/api/v1/print-jobs/agent/heartbeat/"
JOBS = "/api/v1/print-jobs/"


class PrintersAutoOnTests(TestCase):
    def setUp(self):
        # Billing + kitchen screen, Printers off (the "small" preset has Printers on since
        # 2026-10-19, plan-modules.md § Presets).
        self.tenant = provision_trial_tenant(
            slug="autoprint", name="Auto Print", owner_email="owner@autoprint.test",
            password="pass12345", features={"billing.pos", "orders.kds"},
        )
        self.client = APIClient()
        self.agent_auth = {
            "HTTP_X_TENANT_SLUG": "autoprint",
            "HTTP_AUTHORIZATION": f"PrintAgent {ensure_print_agent_token(self.tenant)}",
        }

    def features(self):
        self.tenant.refresh_from_db()
        return set(list_tenant_feature_keys(self.tenant))

    def audits(self):
        return AuditLog.objects.filter(tenant=self.tenant, action="plan.modules.auto_enable")

    def heartbeat(self, agent_id="counter-1"):
        res = self.client.post(HEARTBEAT, {"agent_id": agent_id}, format="json", **self.agent_auth)
        self.assertEqual(res.status_code, 200, res.content)

    def test_first_heartbeat_switches_printers_on_and_keeps_other_modules(self):
        before = self.features()
        self.assertNotIn("hardware.print", before)
        self.heartbeat()
        self.assertEqual(self.features(), before | {"hardware.print"})
        row = self.audits().get()
        self.assertEqual(row.payload["module"], "hardware.print")
        self.assertEqual(row.payload["agent_id"], "counter-1")
        self.assertIsNone(row.actor)

    def test_first_poll_switches_printers_on(self):
        res = self.client.get(f"{JOBS}?status=pending&agent_id=kitchen-1", **self.agent_auth)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIn("hardware.print", self.features())
        self.assertEqual(self.audits().count(), 1)

    def test_switched_off_stays_off_for_a_known_agent(self):
        self.heartbeat()
        set_tenant_features(self.tenant, self.features() - {"hardware.print"})
        self.heartbeat()
        self.client.get(f"{JOBS}?status=pending&agent_id=counter-1", **self.agent_auth)
        self.assertNotIn("hardware.print", self.features())
        self.assertEqual(self.audits().count(), 1)

    def test_already_on_writes_no_audit(self):
        set_tenant_features(self.tenant, self.features() | {"hardware.print"})
        self.heartbeat()
        self.assertFalse(self.audits().exists())

    def test_legacy_poll_without_agent_id_changes_nothing(self):
        res = self.client.get(f"{JOBS}?status=pending", **self.agent_auth)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertNotIn("hardware.print", self.features())
