"""Remove an old print app: superadmin ``DELETE /ops/tenants/<id>/print-agents/<id>/``
(print-jobs.md § Printer map). The shop's ``DELETE /print-jobs/agents/<id>/`` is locked."""
from __future__ import annotations

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.core.models import User
from apps.core.services import ensure_platform_tenant, provision_trial_tenant
from apps.printjobs.models import PrintAgent, PrintJob
from apps.printjobs.services import ONLINE_WINDOW_SECONDS, create_station


class AgentDeleteTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="agentdel", name="Agent Del", owner_email="owner@agentdel.test",
            password="pass12345",
        )
        self.owner_tok = Token.objects.create(
            user=User.objects.get(email="owner@agentdel.test")
        ).key
        cashier = User.objects.create_user(
            tenant=self.tenant, login_name="cash1", password="pass12345", role="cashier"
        )
        self.cash_tok = Token.objects.create(user=cashier).key
        self.other = provision_trial_tenant(
            slug="agentdel2", name="Agent Del 2", owner_email="owner@agentdel2.test",
            password="pass12345",
        )
        self.ops_user = User.objects.create_superuser(
            email="ops@agentdel.test", password="ops-pass-12345", tenant=ensure_platform_tenant(),
            login_name="opsagentdel",
        )
        self.ops = APIClient()
        self.ops.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.ops_user).key}")
        self.client = APIClient()
        stale = timezone.now() - timedelta(seconds=ONLINE_WINDOW_SECONDS + 60)
        self.old = PrintAgent.objects.create(
            tenant=self.tenant, agent_id="cafe-main", last_seen=stale, device_label="old mac"
        )
        self.live = PrintAgent.objects.create(
            tenant=self.tenant, agent_id="counter-1", last_seen=timezone.now()
        )

    def delete(self, agent, tenant=None):
        return self.ops.delete(
            f"/api/v1/ops/tenants/{(tenant or self.tenant).id}/print-agents/{agent.id}/"
        )

    def shop_delete(self, agent, token):
        return self.client.delete(
            f"/api/v1/print-jobs/agents/{agent.id}/",
            HTTP_X_TENANT_SLUG="agentdel",
            HTTP_AUTHORIZATION=f"Token {token}",
        )

    def test_superadmin_removes_offline_agent_jobs_and_stations_survive(self):
        station = create_station(tenant=self.tenant, name="Kitchen")
        self.old.stations.add(station)
        job = PrintJob.objects.create(
            tenant=self.tenant, kind=PrintJob.Kind.KOT, status=PrintJob.Status.PRINTED,
            claimed_by="cafe-main",
        )
        res = self.delete(self.old)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"], {"id": str(self.old.id), "deleted": True})
        self.assertFalse(PrintAgent.objects.filter(pk=self.old.pk).exists())
        job.refresh_from_db()
        self.assertEqual(job.claimed_by, "cafe-main")
        station.refresh_from_db()  # the station itself stays
        row = AuditLog.objects.get(tenant=self.tenant, action="print.agent.delete")
        self.assertEqual(row.actor, self.ops_user)
        self.assertEqual(row.payload["agent_id"], "cafe-main")
        self.assertEqual(row.payload["device_label"], "old mac")

    def test_running_agent_is_refused(self):
        res = self.delete(self.live)
        self.assertEqual(res.status_code, 409, res.content)
        self.assertEqual(res.data["error"]["code"], "agent_online")
        self.assertTrue(PrintAgent.objects.filter(pk=self.live.pk).exists())
        self.assertFalse(AuditLog.objects.filter(action="print.agent.delete").exists())

    def test_recently_polled_agent_counts_as_running(self):
        self.old.last_poll_at = timezone.now()
        self.old.save(update_fields=["last_poll_at"])
        self.assertEqual(self.delete(self.old).status_code, 409)

    def test_shop_staff_get_managed_by_support(self):
        for token in (self.owner_tok, self.cash_tok):
            res = self.shop_delete(self.old, token)
            self.assertEqual(res.status_code, 403)
            self.assertEqual(res.data["error"]["code"], "managed_by_support")
        self.assertTrue(PrintAgent.objects.filter(pk=self.old.pk).exists())

    def test_other_shops_agent_is_not_found(self):
        foreign = PrintAgent.objects.create(tenant=self.other, agent_id="cafe-main")
        self.assertEqual(self.delete(foreign).status_code, 404)
        self.assertTrue(PrintAgent.objects.filter(pk=foreign.pk).exists())
