"""Print app log upload + Superadmin Get log + printer trouble (print-jobs.md § Print app log
+ printer trouble, agent 1.2.6)."""
from __future__ import annotations

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.core.models import User
from apps.core.services import ensure_platform_tenant, provision_trial_tenant
from apps.printjobs.agent_logs import LOG_MAX_CHARS, mask_secrets
from apps.printjobs.models import PrintAgent, PrintAgentLog, PrintJob
from apps.printjobs.tokens import ensure_print_agent_token

UPLOAD = "/api/v1/print-jobs/agent/log/"
HEARTBEAT = "/api/v1/print-jobs/agent/heartbeat/"


class _Base(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="logshop", name="Log Shop", owner_email="owner@logshop.test",
            password="pass12345",
        )
        self.other = provision_trial_tenant(
            slug="logshop2", name="Log Shop 2", owner_email="owner@logshop2.test",
            password="pass12345",
        )
        self.agent_token = ensure_print_agent_token(self.tenant)
        self.owner_token = Token.objects.create(
            user=User.objects.get(email="owner@logshop.test")
        ).key
        self.agent = PrintAgent.objects.create(
            tenant=self.tenant, agent_id="counter-1", last_seen=timezone.now(),
            agent_version="1.2.6", meta={"computer": "MAZAK-PC"},
        )
        self.other_agent = PrintAgent.objects.create(
            tenant=self.other, agent_id="counter-1", last_seen=timezone.now()
        )
        ops_user = User.objects.create_superuser(
            email="ops@logshop.test", password="ops-pass-12345",
            tenant=ensure_platform_tenant(), login_name="opslogshop",
        )
        self.ops_user = ops_user
        self.ops = APIClient()
        self.ops.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=ops_user).key}")
        self.client = APIClient()

    def upload(self, body, *, token=None, keyword="PrintAgent"):
        return self.client.post(
            UPLOAD,
            body,
            format="json",
            HTTP_AUTHORIZATION=f"{keyword} {token or self.agent_token}",
        )

    def heartbeat(self):
        return self.client.post(
            HEARTBEAT,
            {"agent_id": "counter-1", "agent_version": "1.2.6"},
            format="json",
            HTTP_AUTHORIZATION=f"PrintAgent {self.agent_token}",
        )


class AgentLogUploadTests(_Base):
    def test_upload_saves_log(self):
        res = self.upload(
            {"agent_id": "counter-1", "reason": "restarted_after_freeze", "text": "line 1\nline 2"}
        )
        self.assertEqual(res.status_code, 201, res.content)
        data = res.data["data"]
        self.assertEqual(set(data), {"id", "created_at"})
        log = PrintAgentLog.objects.get(pk=data["id"])
        self.assertEqual(log.tenant, self.tenant)
        self.assertEqual(log.agent, self.agent)
        self.assertEqual(log.reason, "restarted_after_freeze")
        self.assertEqual(log.text, "line 1\nline 2")
        self.assertEqual(log.computer, "MAZAK-PC")
        self.assertEqual(log.agent_version, "1.2.6")

    def test_expired_shop_can_still_upload_log(self):
        # Support needs the log most when a shop is stuck; a read-only shop must not block it.
        from datetime import timedelta as _td

        type(self.tenant).objects.filter(pk=self.tenant.pk).update(
            status="trial", trial_ends_at=timezone.now() - _td(minutes=1)
        )
        res = self.upload({"agent_id": "counter-1", "reason": "requested", "text": "x"})
        self.assertEqual(res.status_code, 201, res.content)

    def test_unknown_reason_becomes_requested(self):
        res = self.upload({"agent_id": "counter-1", "reason": "bored", "text": "x"})
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(PrintAgentLog.objects.get().reason, "requested")

    def test_unknown_agent_404(self):
        res = self.upload({"agent_id": "nobody", "text": "x"})
        self.assertEqual(res.status_code, 404, res.content)
        self.assertFalse(PrintAgentLog.objects.exists())

    def test_other_shops_agent_id_is_not_reachable(self):
        # The other shop has "counter-1" too: our token only ever reaches our agent.
        other_token = ensure_print_agent_token(self.other)
        res = self.upload({"agent_id": "counter-1", "text": "theirs"}, token=other_token)
        self.assertEqual(res.status_code, 201, res.content)
        log = PrintAgentLog.objects.get()
        self.assertEqual(log.tenant, self.other)
        self.assertEqual(log.agent, self.other_agent)

    def test_staff_token_403_and_no_auth_401_bad_token_401(self):
        res = self.client.post(
            UPLOAD, {"agent_id": "counter-1", "text": "x"}, format="json",
            HTTP_AUTHORIZATION=f"Token {self.owner_token}", HTTP_X_TENANT_SLUG="logshop",
        )
        self.assertEqual(res.status_code, 403, res.content)
        res = self.client.post(
            UPLOAD, {"agent_id": "counter-1", "text": "x"}, format="json",
            HTTP_X_TENANT_SLUG="logshop",
        )
        self.assertEqual(res.status_code, 401, res.content)
        res = self.upload({"agent_id": "counter-1", "text": "x"}, token="nope")
        self.assertEqual(res.status_code, 401, res.content)
        self.assertFalse(PrintAgentLog.objects.exists())

    def test_long_text_keeps_the_end(self):
        text = "A" * 1000 + "B" * LOG_MAX_CHARS
        res = self.upload({"agent_id": "counter-1", "text": text})
        self.assertEqual(res.status_code, 201, res.content)
        log = PrintAgentLog.objects.get()
        self.assertEqual(len(log.text), LOG_MAX_CHARS)
        self.assertEqual(set(log.text), {"B"})

    def test_secrets_masked(self):
        text = (
            "GET /poll Authorization: PrintAgent abcdEFGH12345678\n"
            "auth PrintAgent zzzzSECRETzzzz in header\n"
            "token: s3cr3tTokenValue\n"
            '{"token": "anotherSecretValue", "x": 1}\n'
            "print_agent_token=yetAnotherSecret1\n"
            "Token: 6 bill printed\n"
        )
        res = self.upload({"agent_id": "counter-1", "text": text})
        self.assertEqual(res.status_code, 201, res.content)
        saved = PrintAgentLog.objects.get().text
        for secret in (
            "abcdEFGH12345678", "zzzzSECRETzzzz", "s3cr3tTokenValue", "anotherSecretValue",
            "yetAnotherSecret1",
        ):
            self.assertNotIn(secret, saved)
        self.assertIn("Authorization: ***", saved)
        self.assertIn("PrintAgent ***", saved)
        self.assertIn('"token": "***"', saved)
        self.assertIn("Token: 6 bill printed", saved)  # a bill's token number stays
        self.assertNotIn(self.agent_token, mask_secrets(f"PrintAgent {self.agent_token}"))

    def test_prune_newest_ten_and_thirty_days(self):
        for i in range(12):
            PrintAgentLog.objects.create(
                tenant=self.tenant, agent=self.agent, text=f"old {i}",
            )
        PrintAgentLog.objects.filter(tenant=self.tenant).update(
            created_at=timezone.now() - timedelta(hours=1)
        )
        ancient = PrintAgentLog.objects.filter(tenant=self.tenant).first()
        PrintAgentLog.objects.filter(pk=ancient.pk).update(
            created_at=timezone.now() - timedelta(days=31)
        )
        theirs = PrintAgentLog.objects.create(tenant=self.other, agent=self.other_agent, text="x")
        res = self.upload({"agent_id": "counter-1", "text": "fresh"})
        self.assertEqual(res.status_code, 201, res.content)
        mine = PrintAgentLog.objects.filter(tenant=self.tenant)
        self.assertEqual(mine.count(), 10)
        self.assertTrue(mine.filter(text="fresh").exists())
        self.assertFalse(mine.filter(pk=ancient.pk).exists())
        self.assertTrue(PrintAgentLog.objects.filter(pk=theirs.pk).exists())

    def test_rate_limit_six_per_ten_minutes(self):
        for _ in range(6):
            self.assertEqual(
                self.upload({"agent_id": "counter-1", "text": "x"}).status_code, 201
            )
        res = self.upload({"agent_id": "counter-1", "text": "x"})
        self.assertEqual(res.status_code, 429, res.content)
        self.assertEqual(PrintAgentLog.objects.count(), 6)
        PrintAgentLog.objects.update(created_at=timezone.now() - timedelta(minutes=11))
        self.assertEqual(self.upload({"agent_id": "counter-1", "text": "x"}).status_code, 201)

    def test_send_log_round_trip(self):
        res = self.heartbeat()
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIs(res.data["data"]["send_log"], False)

        res = self.ops.post(
            f"/api/v1/ops/tenants/{self.tenant.id}/print-agents/{self.agent.id}/log-request/"
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIsNotNone(res.data["data"]["log_requested_at"])
        self.assertIs(self.heartbeat().data["data"]["send_log"], True)

        # A freeze upload does not answer the request.
        self.upload({"agent_id": "counter-1", "reason": "crash", "text": "boom"})
        self.assertIs(self.heartbeat().data["data"]["send_log"], True)

        res = self.upload({"agent_id": "counter-1", "reason": "requested", "text": "here"})
        self.assertEqual(res.status_code, 201, res.content)
        self.agent.refresh_from_db()
        self.assertIsNone(self.agent.log_requested_at)
        self.assertIs(self.heartbeat().data["data"]["send_log"], False)


class OpsAgentLogTests(_Base):
    def base(self, tenant=None, agent=None):
        return (
            f"/api/v1/ops/tenants/{(tenant or self.tenant).id}"
            f"/print-agents/{(agent or self.agent).id}/"
        )

    def test_log_request_audited_and_row_shape(self):
        res = self.ops.post(self.base() + "log-request/")
        self.assertEqual(res.status_code, 200, res.content)
        row = res.data["data"]
        self.assertEqual(row["agent_id"], "counter-1")
        self.assertIsNotNone(row["log_requested_at"])
        self.assertIsNone(row["last_log"])
        self.assertEqual(row["failed_30m"], 0)
        audit = AuditLog.objects.get(action="print.agent.log_request")
        self.assertEqual(audit.tenant, self.tenant)
        self.assertEqual(audit.actor, self.ops_user)
        self.assertEqual(audit.payload, {"agent_id": "counter-1"})

    def test_list_and_detail(self):
        self.upload({"agent_id": "counter-1", "reason": "crash", "text": "first"})
        self.upload({"agent_id": "counter-1", "reason": "requested", "text": "second!"})
        res = self.ops.get(self.base() + "logs/")
        self.assertEqual(res.status_code, 200, res.content)
        rows = res.data["data"]
        self.assertEqual([r["reason"] for r in rows], ["requested", "crash"])
        self.assertEqual(
            set(rows[0]), {"id", "reason", "created_at", "agent_version", "computer", "size"}
        )
        self.assertEqual(rows[0]["size"], len("second!"))
        self.assertEqual(rows[0]["computer"], "MAZAK-PC")

        res = self.ops.get(self.base() + f"logs/{rows[0]['id']}/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"]["text"], "second!")
        self.assertEqual(res.data["data"]["id"], rows[0]["id"])
        audit = AuditLog.objects.get(action="print.agent.log_read")
        self.assertEqual(audit.payload, {"agent_id": "counter-1", "log_id": rows[0]["id"]})

        # Agents list carries last_log + log_requested_at + failed_30m.
        PrintJob.objects.create(
            tenant=self.tenant, kind="bill", status="failed", claimed_by="counter-1",
            error_message="Paper out",
        )
        PrintJob.objects.create(
            tenant=self.tenant, kind="bill", status="failed", claimed_by="other-pc",
        )
        res = self.ops.get(f"/api/v1/ops/tenants/{self.tenant.id}/print-agents/")
        self.assertEqual(res.status_code, 200, res.content)
        (row,) = res.data["data"]
        self.assertEqual(row["last_log"]["id"], rows[0]["id"])
        self.assertEqual(row["last_log"]["reason"], "requested")
        self.assertIsNone(row["log_requested_at"])
        self.assertEqual(row["failed_30m"], 1)

    def test_another_shops_agent_or_log_404(self):
        log = PrintAgentLog.objects.create(tenant=self.other, agent=self.other_agent, text="x")
        self.assertEqual(self.ops.post(self.base(agent=self.other_agent) + "log-request/").status_code, 404)
        self.assertEqual(self.ops.get(self.base(agent=self.other_agent) + "logs/").status_code, 404)
        self.assertEqual(self.ops.get(self.base() + f"logs/{log.id}/").status_code, 404)
        self.other_agent.refresh_from_db()
        self.assertIsNone(self.other_agent.log_requested_at)
        self.assertFalse(AuditLog.objects.filter(action__startswith="print.agent.log").exists())

    def test_platform_tenant_400_and_shop_owner_403(self):
        platform = ensure_platform_tenant()
        res = self.ops.get(f"/api/v1/ops/tenants/{platform.id}/print-agents/{self.agent.id}/logs/")
        self.assertEqual(res.status_code, 400, res.content)
        owner = APIClient()
        owner.credentials(HTTP_AUTHORIZATION=f"Token {self.owner_token}")
        self.assertEqual(owner.post(self.base() + "log-request/").status_code, 403)
        self.assertEqual(owner.get(self.base() + "logs/").status_code, 403)
        log = PrintAgentLog.objects.create(tenant=self.tenant, agent=self.agent, text="x")
        self.assertEqual(owner.get(self.base() + f"logs/{log.id}/").status_code, 403)


class PrinterTroubleTests(_Base):
    def trouble(self, slug="logshop"):
        res = self.ops.get("/api/v1/ops/tenants/")
        self.assertEqual(res.status_code, 200, res.content)
        rows = {r["slug"]: r for r in res.data["data"]}
        return rows[slug]["print_agents_summary"]["trouble"]

    def fail(self, n, *, error="Timed out after 5s waiting for printer (print app offline)",
             claimed_by="", kind="bill", tenant=None):
        for _ in range(n):
            PrintJob.objects.create(
                tenant=tenant or self.tenant, kind=kind, status="failed",
                error_message=error, claimed_by=claimed_by,
            )

    def test_none_below_three(self):
        self.fail(2)
        self.fail(5, kind="drawer_kick")  # drawer kicks never count
        old = PrintJob.objects.create(tenant=self.tenant, kind="bill", status="failed")
        PrintJob.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(minutes=31))
        self.assertIsNone(self.trouble())

    def test_app_silent(self):
        self.fail(28)
        t = self.trouble()
        self.assertEqual(t["kind"], "app_silent")
        self.assertEqual(t["failed_30m"], 28)
        self.assertTrue(t["last_error"].startswith("Timed out"))
        self.assertIsNotNone(t["since"])
        self.assertIsNone(self.trouble("logshop2"))

    def test_printer_failing(self):
        self.fail(2)
        self.fail(1, error="USB printer not found " + "x" * 300, claimed_by="counter-1")
        t = self.trouble()
        self.assertEqual(t["kind"], "printer_failing")
        self.assertEqual(t["failed_30m"], 3)
        self.assertTrue(t["last_error"].startswith("USB printer not found"))
        self.assertEqual(len(t["last_error"]), 200)

    def test_app_restarted(self):
        log = PrintAgentLog.objects.create(
            tenant=self.tenant, agent=self.agent, reason="restarted_after_freeze", text="x"
        )
        t = self.trouble()
        self.assertEqual(t["kind"], "app_restarted")
        self.assertEqual(t["failed_30m"], 0)
        self.assertIsNone(t["last_error"])
        PrintAgentLog.objects.filter(pk=log.pk).update(
            created_at=timezone.now() - timedelta(hours=25)
        )
        self.assertIsNone(self.trouble())
        PrintAgentLog.objects.create(tenant=self.tenant, agent=self.agent, reason="requested")
        self.assertIsNone(self.trouble())

    def test_shop_detail_carries_trouble(self):
        self.fail(3)
        from apps.core.ops_views import _shop_payload  # single-shop answers (PATCH, seed…)

        data = _shop_payload(self.tenant)
        self.assertEqual(data["print_agents_summary"]["trouble"]["kind"], "app_silent")

    def test_shop_list_query_count_does_not_grow_with_trouble(self):
        self.fail(3)
        self.fail(3, tenant=self.other)
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as ctx:
            self.ops.get("/api/v1/ops/tenants/")
        trouble_queries = [
            q for q in ctx.captured_queries
            if "printjobs_printjob" in q["sql"] and "COUNT" in q["sql"].upper()
        ]
        self.assertEqual(len(trouble_queries), 1)
