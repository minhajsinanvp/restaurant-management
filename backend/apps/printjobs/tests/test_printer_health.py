"""Paper low + printer check (1.2.6) and printer setup checklist + 1.2.7 extras
(print-jobs.md): paper counter, auto new roll, new-roll endpoints, map switches, backup
printer copy, WiFi route suffix, setup steps, shop logo, reprint event, paper use."""
from __future__ import annotations

import io
import shutil
import tempfile
from datetime import timedelta

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.core.models import User
from apps.core.services import (
    enable_tenant_feature,
    ensure_platform_tenant,
    provision_trial_tenant,
)
from apps.printjobs.models import PrintAgent, PrintAgentLog, PrintJob
from apps.printjobs.printer_health import AgentExtras, paper_state
from apps.printjobs.services import (
    create_station,
    enqueue_print_job,
    expire_stale_print_jobs,
)
from apps.printjobs.tokens import ensure_print_agent_token

HEARTBEAT = "/api/v1/print-jobs/agent/heartbeat/"
WIFI = {"transport": "network", "label": "WiFi", "address": "192.168.1.50:9100"}


def _png(width=40, height=20, fmt="PNG") -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(buf, fmt)
    return buf.getvalue()


class _Base(TestCase):
    slug = "papershop"

    def setUp(self):
        cache.clear()
        self.tenant = provision_trial_tenant(
            slug=self.slug, name="Paper Shop", owner_email=f"owner@{self.slug}.test",
            password="pass12345",
        )
        self.other = provision_trial_tenant(
            slug=f"{self.slug}2", name="Paper Shop 2", owner_email=f"owner@{self.slug}2.test",
            password="pass12345",
        )
        enable_tenant_feature(self.tenant, "hardware.print")
        self.agent_auth = {
            "HTTP_AUTHORIZATION": f"PrintAgent {ensure_print_agent_token(self.tenant)}",
        }
        self.owner_tok = Token.objects.create(
            user=User.objects.get(email=f"owner@{self.slug}.test")
        ).key
        cashier = User.objects.create_user(
            tenant=self.tenant, login_name="cash1", password="pass12345", role="cashier"
        )
        self.cash_tok = Token.objects.create(user=cashier).key
        ops_user = User.objects.create_superuser(
            email=f"ops@{self.slug}.test", password="ops-pass-12345",
            tenant=ensure_platform_tenant(), login_name=f"ops{self.slug}",
        )
        self.ops = APIClient()
        self.ops.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=ops_user).key}")
        self.client = APIClient()
        self.receipt = create_station(tenant=self.tenant, name="Bills", is_receipt=True)
        self.kitchen = create_station(tenant=self.tenant, name="Kitchen", is_default_kitchen=True)
        now = timezone.now()
        self.counter = PrintAgent.objects.create(
            tenant=self.tenant, agent_id="counter", device_label="Counter", last_seen=now,
            agent_version="1.2.7",
        )
        self.counter.stations.add(self.receipt)
        self.kitchen_pc = PrintAgent.objects.create(
            tenant=self.tenant, agent_id="kitchen", device_label="Kitchen PC", last_seen=now,
            agent_version="1.2.7",
        )
        self.kitchen_pc.stations.add(self.kitchen)
        self.elsewhere = PrintAgent.objects.create(
            tenant=self.other, agent_id="counter", last_seen=now
        )

    def staff(self, token):
        return {"HTTP_AUTHORIZATION": f"Token {token}", "HTTP_X_TENANT_SLUG": self.slug}

    def job(self, kind="bill", status="printing", claimed_by="counter", **kw):
        return PrintJob.objects.create(
            tenant=self.tenant, kind=kind, status=status, claimed_by=claimed_by,
            station=kw.pop("station", self.receipt if kind == "bill" else self.kitchen), **kw,
        )

    def ack(self, job, **body):
        return self.client.post(
            f"/api/v1/print-jobs/{job.id}/ack/", body, format="json", **self.agent_auth
        )

    def heartbeat(self, agent_id="counter", **meta):
        return self.client.post(
            HEARTBEAT, {"agent_id": agent_id, "agent_version": "1.2.7", "meta": meta},
            format="json", **self.agent_auth,
        )

    def poll(self, agent_id):
        return self.client.get(f"/api/v1/print-jobs/?agent_id={agent_id}", **self.agent_auth)


class PaperCounterTests(_Base):
    def test_bill_average_and_bills_left(self):
        for mm in (90, 100, 110):
            res = self.ack(self.job(), status="printed", paper_used_mm=mm)
            self.assertEqual(res.status_code, 200, res.content)
        self.counter.refresh_from_db()
        self.assertEqual(self.counter.roll_used_mm, 300)
        self.assertEqual(self.counter.avg_bill_mm, 100)
        # KOT slips count on the roll but not in the bill average.
        kot = self.job(kind="kot", claimed_by="counter")
        self.ack(kot, status="printed", paper_used_mm=60)
        self.counter.refresh_from_db()
        self.assertEqual(self.counter.roll_used_mm, 360)
        self.assertEqual(self.counter.avg_bill_mm, 100)
        kot.refresh_from_db()
        self.assertEqual(kot.paper_used_mm, 60)
        paper = self.heartbeat().data["data"]["paper"]
        # 80 mm default roll = 50 m → (50000 - 360) / 100 = 496.
        self.assertEqual(paper["bills_left"], 496)
        self.assertEqual(paper["roll_length_m"], 50)
        self.assertEqual(paper["used_pct"], 1)
        self.assertFalse(paper["low"])
        self.assertIsNone(paper["source"])

    def test_average_null_until_three_bills_and_last_twenty(self):
        self.ack(self.job(), status="printed", paper_used_mm=100)
        self.ack(self.job(), status="printed", paper_used_mm=100)
        self.counter.refresh_from_db()
        self.assertIsNone(self.counter.avg_bill_mm)
        self.assertIsNone(paper_state(self.counter)["bills_left"])
        for _ in range(25):
            self.ack(self.job(), status="printed", paper_used_mm=200)
        self.counter.refresh_from_db()
        self.assertEqual(len(self.counter.bill_mm_samples), 20)
        self.assertEqual(self.counter.avg_bill_mm, 200)

    def test_repeated_printed_ack_counts_once_and_old_apps_feed_nothing(self):
        job = self.job()
        self.ack(job, status="printed", paper_used_mm=100)
        self.ack(job, status="printed", paper_used_mm=100)
        self.ack(self.job(), status="printed")  # old app: no paper_used_mm
        self.counter.refresh_from_db()
        self.assertEqual(self.counter.roll_used_mm, 100)

    def test_counter_low_sensor_wins_and_off(self):
        self.counter.roll_length_m = 5
        self.counter.roll_used_mm = 4600
        self.counter.avg_bill_mm = 100
        self.counter.save()
        paper = paper_state(self.counter)
        self.assertEqual((paper["bills_left"], paper["low"], paper["source"]), (4, True, "counter"))
        self.assertEqual(paper["used_pct"], 92)
        self.counter.meta = {"paper_sensor": "near_end"}
        self.assertEqual(paper_state(self.counter)["source"], "sensor")
        self.counter.paper_low_bills = 3
        self.counter.meta = {"paper_sensor": "ok"}
        self.assertFalse(paper_state(self.counter)["low"])
        self.counter.paper_low_enabled = False
        self.assertIsNone(paper_state(self.counter))

    def test_58mm_default_roll(self):
        self.counter.paper_mm = 58
        self.assertEqual(paper_state(self.counter)["roll_length_m"], 25)

    def test_bad_paper_used_mm_400(self):
        res = self.ack(self.job(), status="printed", paper_used_mm=-5)
        self.assertEqual(res.status_code, 400, res.content)


class NewRollTests(_Base):
    def test_sensor_out_then_ok_resets_counter(self):
        self.counter.roll_used_mm = 40000
        self.counter.save()
        self.heartbeat(paper_sensor="out")
        self.counter.refresh_from_db()
        self.assertEqual(self.counter.roll_used_mm, 40000)
        self.heartbeat(paper_sensor="ok")
        self.counter.refresh_from_db()
        self.assertEqual(self.counter.roll_used_mm, 0)
        self.assertIsNotNone(self.counter.roll_started_at)
        audit = AuditLog.objects.get(action="print.agent.new_roll")
        self.assertEqual(audit.payload["source"], "sensor")
        self.heartbeat(paper_sensor="ok")  # ok → ok: nothing
        self.assertEqual(AuditLog.objects.filter(action="print.agent.new_roll").count(), 1)

    def test_staff_new_roll_floor_role_and_other_shop_404(self):
        self.counter.roll_used_mm = 1234
        self.counter.save()
        url = f"/api/v1/print-jobs/agents/{self.counter.id}/new-roll/"
        res = self.client.post(url, {}, format="json", **self.staff(self.cash_tok))
        self.assertEqual(res.status_code, 200, res.content)
        row = res.data["data"]
        self.assertEqual(row["paper"]["used_pct"], 0)
        self.assertIn("setup", row)
        self.assertEqual(
            AuditLog.objects.get(action="print.agent.new_roll").payload["source"], "staff"
        )
        res = self.client.post(
            f"/api/v1/print-jobs/agents/{self.elsewhere.id}/new-roll/", {}, format="json",
            **self.staff(self.cash_tok),
        )
        self.assertEqual(res.status_code, 404)

    def test_agent_new_roll(self):
        res = self.client.post(
            "/api/v1/print-jobs/agent/new-roll/", {"agent_id": "counter"}, format="json",
            **self.agent_auth,
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"]["agent_id"], "counter")
        self.assertIn("paper", res.data["data"])
        res = self.client.post(
            "/api/v1/print-jobs/agent/new-roll/", {"agent_id": "nobody"}, format="json",
            **self.agent_auth,
        )
        self.assertEqual(res.status_code, 404)
        res = self.client.post(
            "/api/v1/print-jobs/agent/new-roll/", {"agent_id": "counter"}, format="json",
            **self.staff(self.owner_tok),
        )
        self.assertEqual(res.status_code, 403)

    def test_ops_new_roll(self):
        res = self.ops.post(
            f"/api/v1/ops/tenants/{self.tenant.id}/print-agents/{self.counter.id}/new-roll/"
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIn("failed_30m", res.data["data"])
        res = self.ops.post(
            f"/api/v1/ops/tenants/{self.tenant.id}/print-agents/{self.elsewhere.id}/new-roll/"
        )
        self.assertEqual(res.status_code, 404)


class RowsAndHeartbeatTests(_Base):
    def test_heartbeat_response_fields(self):
        data = self.heartbeat(printer_warning="Cover open").data["data"]
        for key in (
            "paper", "backup_route", "kot_buzzer", "reprint_last_enabled", "self_check_enabled",
            "setup", "send_log",
        ):
            self.assertIn(key, data)
        self.assertIsNone(data["backup_route"])
        self.assertIs(data["reprint_last_enabled"], True)
        self.assertIs(data["kot_buzzer"], False)

    def test_staff_rows_carry_warning_self_check_capabilities(self):
        today = timezone.now().isoformat()
        self.heartbeat(
            printer_warning="Cover open " + "x" * 200,
            self_check={"at": today, "ok": False, "problems": ["Paper low"]},
            capabilities={"checked_at": today, "cutter": "yes", "connections": [WIFI]},
            paper_sensor="near_end",
        )
        res = self.client.get("/api/v1/print-jobs/agents/", **self.staff(self.cash_tok))
        self.assertEqual(res.status_code, 200, res.content)
        row = next(r for r in res.data["data"] if r["agent_id"] == "counter")
        self.assertEqual(len(row["printer_warning"]), 120)
        self.assertEqual(row["self_check"]["problems"], ["Paper low"])
        self.assertEqual(row["capabilities"]["cutter"], "yes")
        self.assertEqual(row["paper"]["sensor"], "near_end")
        self.assertTrue(row["paper"]["low"])

    def test_route_backup_suffix(self):
        job = self.job()
        res = self.ack(job, status="printed", device_label="Counter", route="backup")
        self.assertEqual(res.status_code, 200, res.content)
        job.refresh_from_db()
        self.assertEqual(job.device_label, "Counter (WiFi backup)")
        job2 = self.job()
        self.ack(job2, status="printed", device_label="Counter", route="main")
        job2.refresh_from_db()
        self.assertEqual(job2.device_label, "Counter")
        res = self.ack(self.job(), status="printed", route="wifi")
        self.assertEqual(res.status_code, 400)


class MapSwitchTests(_Base):
    def map_put(self, changes: dict[str, dict]):
        base = f"/api/v1/ops/tenants/{self.tenant.id}/printer-map/"
        current = self.ops.get(base).data["data"]
        printers = []
        for row in current["printers"]:
            item = {
                "id": row["id"], "branch_id": row["branch_id"], "bills": row["bills"],
                "kot": row["kot"], "cash_drawer": row["cash_drawer"],
                "section_ids": row["section_ids"],
            }
            item.update(changes.get(row["agent_id"], {}))
            printers.append(item)
        return self.ops.put(base, {"printers": printers}, format="json")

    def test_get_row_fields(self):
        row = next(
            r for r in self.ops.get(f"/api/v1/ops/tenants/{self.tenant.id}/printer-map/").data["data"]["printers"]
            if r["agent_id"] == "counter"
        )
        for key in (
            "paper_low_enabled", "roll_length_m", "paper_low_bills", "paper", "capabilities",
            "backup_route_enabled", "backup_route", "backup_printer_id", "self_check_enabled",
            "kot_buzzer", "reprint_last_enabled", "printer_warning", "self_check", "setup",
        ):
            self.assertIn(key, row)
        self.assertIsNone(row["roll_length_m"])
        self.assertEqual(row["paper_low_bills"], 5)

    def test_saves_switches_and_audits(self):
        self.counter.meta = {"capabilities": {"connections": [WIFI]}}
        self.counter.save()
        res = self.map_put({
            "counter": {
                "paper_low_enabled": False, "roll_length_m": 62.5, "paper_low_bills": 8,
                "backup_route_enabled": True,
                "backup_route": {"transport": "network", "host": "192.168.1.50", "port": 9100},
                "backup_printer_id": str(self.kitchen_pc.id), "kot_buzzer": True,
                "self_check_enabled": False, "reprint_last_enabled": False,
            },
        })
        self.assertEqual(res.status_code, 200, res.content)
        self.counter.refresh_from_db()
        self.assertFalse(self.counter.paper_low_enabled)
        self.assertEqual(float(self.counter.roll_length_m), 62.5)
        self.assertEqual(self.counter.paper_low_bills, 8)
        self.assertEqual(self.counter.backup_printer_id, self.kitchen_pc.id)
        self.assertEqual(self.counter.backup_route["host"], "192.168.1.50")
        row = next(r for r in res.data["data"]["printers"] if r["agent_id"] == "counter")
        self.assertEqual(row["roll_length_m"], 62.5)
        self.assertIsNone(row["paper"])
        audit = AuditLog.objects.filter(action="print.map.update").latest("created_at")
        self.assertEqual(audit.payload["printer_settings"]["counter"]["paper_low_bills"], [5, 8])
        hb = self.heartbeat(capabilities={"connections": [WIFI]}).data["data"]
        self.assertEqual(hb["backup_route"]["port"], 9100)
        self.assertIs(hb["kot_buzzer"], True)
        # Missing keys stay as they are; null roll length = default.
        res = self.map_put({"counter": {"roll_length_m": None}})
        self.assertEqual(res.status_code, 200, res.content)
        self.counter.refresh_from_db()
        self.assertIsNone(self.counter.roll_length_m)
        self.assertEqual(self.counter.paper_low_bills, 8)

    def test_validation(self):
        bad = [
            {"roll_length_m": 4},
            {"roll_length_m": 301},
            {"roll_length_m": "abc"},
            {"paper_low_bills": 0},
            {"paper_low_bills": 51},
            {"paper_low_bills": True},
            {"kot_buzzer": "yes"},
            {"backup_printer_id": str(self.counter.id)},  # itself
            {"backup_printer_id": str(self.elsewhere.id)},  # another shop's
            {"backup_route": {"transport": "network", "host": "10.0.0.9", "port": 9100}},  # not found
            {"backup_route_enabled": True},  # no route
        ]
        for change in bad:
            with self.subTest(change=change):
                res = self.map_put({"counter": change})
                self.assertEqual(res.status_code, 400, res.content)
        self.counter.refresh_from_db()
        self.assertEqual(self.counter.paper_low_bills, 5)
        self.assertIsNone(self.counter.backup_printer_id)


class BackupPrinterTests(_Base):
    def setUp(self):
        super().setUp()
        self.counter.backup_printer = self.kitchen_pc
        self.counter.save()

    def test_failed_bill_ack_queues_one_copy_for_backup(self):
        job = self.job(payload={"total": "95.00"})
        res = self.ack(job, status="failed", error_message="USB printer not found")
        self.assertEqual(res.status_code, 200, res.content)
        copy = PrintJob.objects.get(backup_of=job)
        self.assertEqual(copy.for_agent, "kitchen")
        self.assertEqual(copy.status, "pending")
        self.assertEqual(copy.payload["backup_note"], "COPY – main printer failed")
        self.assertEqual(copy.payload["total"], "95.00")
        audit = AuditLog.objects.get(action="print.job.backup")
        self.assertEqual(
            audit.payload, {"job_id": str(job.id), "from_agent": "counter", "to_agent": "kitchen"}
        )
        # Only the backup printer takes it.
        self.assertEqual([j["id"] for j in self.poll("counter").data["data"]], [])
        cache.clear()
        self.assertEqual([j["id"] for j in self.poll("kitchen").data["data"]], [str(copy.id)])
        # POS status: the original carries its copy.
        res = self.client.get("/api/v1/print-jobs/?kind=bill", **self.staff(self.owner_tok))
        original = next(j for j in res.data["data"] if j["id"] == str(job.id))
        self.assertEqual(
            original["backup_job"], {"id": str(copy.id), "status": "printing", "agent_name": "Kitchen PC"}
        )
        copy_row = next(j for j in res.data["data"] if j["id"] == str(copy.id))
        self.assertEqual(str(copy_row["backup_of"]), str(job.id))
        # The copy failing never makes another copy; a second failure of the original neither.
        self.ack(copy, status="failed", error_message="x")
        job.status = "printing"
        job.save()
        self.ack(job, status="failed", error_message="again")
        self.assertEqual(PrintJob.objects.filter(backup_of__isnull=False).count(), 1)

    def test_no_copy_for_kot_or_offline_backup_or_no_backup(self):
        kot = self.job(kind="kot")
        self.ack(kot, status="failed", error_message="x")
        self.assertFalse(PrintJob.objects.filter(backup_of=kot).exists())
        self.kitchen_pc.last_seen = timezone.now() - timedelta(minutes=5)
        self.kitchen_pc.save()
        bill = self.job()
        self.ack(bill, status="failed", error_message="x")
        self.assertFalse(PrintJob.objects.filter(backup_of=bill).exists())
        self.kitchen_pc.last_seen = timezone.now()
        self.kitchen_pc.save()
        self.counter.backup_printer = None
        self.counter.save()
        bill2 = self.job()
        self.ack(bill2, status="failed", error_message="x")
        self.assertFalse(PrintJob.objects.filter(backup_of=bill2).exists())

    def test_credit_note_copy(self):
        note = self.job(kind="credit_note")
        self.ack(note, status="failed", error_message="x")
        self.assertTrue(PrintJob.objects.filter(backup_of=note).exists())

    def test_auto_expired_bill_gets_copy(self):
        job = self.job(status="pending", claimed_by="")
        PrintJob.objects.filter(pk=job.pk).update(queued_at=timezone.now() - timedelta(minutes=2))
        expire_stale_print_jobs(tenant=self.tenant)
        job.refresh_from_db()
        self.assertEqual(job.status, "failed")
        copy = PrintJob.objects.get(backup_of=job)
        self.assertEqual(copy.for_agent, "kitchen")
        # The copy expiring too never chains.
        PrintJob.objects.filter(pk=copy.pk).update(queued_at=timezone.now() - timedelta(minutes=2))
        expire_stale_print_jobs(tenant=self.tenant)
        self.assertEqual(PrintJob.objects.filter(backup_of__isnull=False).count(), 1)


class SetupChecklistTests(_Base):
    def steps(self, agent):
        agent.refresh_from_db()
        agent = PrintAgent.objects.prefetch_related("stations").get(pk=agent.pk)
        setup = AgentExtras(self.tenant, [agent]).setup(agent)
        return setup, {s["key"]: s for s in setup["steps"]}

    def test_fresh_bill_printer(self):
        setup, s = self.steps(self.counter)
        self.assertEqual(s["connected"]["state"], "done")
        self.assertEqual(s["prints"]["state"], "done")
        self.assertEqual(s["paper_width"]["state"], "todo")
        self.assertEqual(s["sensors"]["state"], "todo")
        self.assertEqual(s["cutter"]["state"], "todo")
        self.assertEqual(s["drawer"]["state"], "na")  # branch drawer off
        self.assertEqual(s["backup_route"]["state"], "na")
        self.assertEqual(s["backup_printer"]["state"], "todo")
        self.assertEqual(s["buzzer"]["state"], "na")  # bill-only
        self.assertEqual(s["logo"]["state"], "na")
        self.assertEqual(s["log_upload"]["hint"], "Press Get log once to test.")
        self.assertEqual(s["self_check"]["state"], "todo")
        self.assertFalse(setup["all_set"])
        todo = sum(1 for x in setup["steps"] if x["state"] == "todo")
        self.assertEqual(setup["done"] + todo, setup["total"])
        self.assertEqual(setup["total"], len(setup["steps"]))

    def test_kot_printer_has_no_drawer_step_and_needs_buzzer(self):
        _, s = self.steps(self.kitchen_pc)
        self.assertNotIn("drawer", s)
        self.assertEqual(s["buzzer"]["state"], "todo")
        self.assertEqual(s["logo"]["state"], "na")

    def test_wifi_found_but_off_and_self_check_problems(self):
        now = timezone.now().isoformat()
        self.counter.meta = {
            "capabilities": {"checked_at": now, "cutter": "no", "paper_mm": 80,
                             "connections": [WIFI]},
            "self_check": {"at": now, "ok": False, "problems": ["Cover open", "Paper low"]},
        }
        self.counter.save()
        _, s = self.steps(self.counter)
        self.assertEqual(s["backup_route"]["state"], "todo")
        self.assertEqual(s["backup_route"]["hint"], "This printer also has WiFi: turn on backup.")
        self.assertEqual(s["cutter"]["state"], "na")
        self.assertEqual(s["paper_width"]["state"], "done")
        self.assertEqual(s["sensors"]["state"], "done")
        self.assertEqual(s["self_check"]["hint"], "Cover open, Paper low")
        self.counter.self_check_enabled = False
        self.counter.paper_low_enabled = False
        self.counter.save()
        _, s = self.steps(self.counter)
        self.assertEqual(s["self_check"]["state"], "na")
        self.assertEqual(s["paper_low"]["state"], "na")

    def test_all_set(self):
        now = timezone.now().isoformat()
        self.counter.meta = {
            "capabilities": {"checked_at": now, "cutter": "yes", "paper_mm": 80, "connections": [WIFI]},
            "self_check": {"at": now, "ok": True, "problems": []},
        }
        self.counter.backup_route_enabled = True
        self.counter.backup_route = {"transport": "network", "host": "192.168.1.50", "port": 9100}
        self.counter.backup_printer = self.kitchen_pc
        self.counter.save()
        PrintAgentLog.objects.create(tenant=self.tenant, agent=self.counter, text="x")
        setup, s = self.steps(self.counter)
        self.assertTrue(setup["all_set"], [x for x in setup["steps"] if x["state"] == "todo"])
        self.assertEqual(setup["done"], setup["total"])

    def test_shop_list_setup_todo(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        expected = sum(
            1
            for a in (self.counter, self.kitchen_pc)
            for x in self.steps(a)[0]["steps"]
            if x["state"] == "todo"
        )
        with CaptureQueriesContext(connection) as ctx:
            res = self.ops.get("/api/v1/ops/tenants/")
        rows = {r["slug"]: r for r in res.data["data"]}
        self.assertEqual(rows[self.slug]["print_agents_summary"]["setup_todo"], expected)
        self.assertGreater(rows[f"{self.slug}2"]["print_agents_summary"]["setup_todo"], 0)
        log_queries = [q for q in ctx.captured_queries if "printjobs_printagentlog" in q["sql"]]
        self.assertLessEqual(len(log_queries), 2)  # trouble + setup, not per shop
        PrintAgent.objects.filter(tenant=self.other).delete()
        res = self.ops.get("/api/v1/ops/tenants/")
        rows = {r["slug"]: r for r in res.data["data"]}
        self.assertIsNone(rows[f"{self.slug}2"]["print_agents_summary"]["setup_todo"])

    def test_one_printer_shop_backup_printer_na(self):
        self.kitchen_pc.delete()
        _, s = self.steps(self.counter)
        self.assertEqual(s["backup_printer"]["state"], "na")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="mm-logo-test-"))
class LogoTests(_Base):
    @classmethod
    def tearDownClass(cls):
        from django.conf import settings

        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def url(self):
        return f"/api/v1/ops/tenants/{self.tenant.id}/bill-logo/"

    def upload(self, data: bytes, name="logo.png", field="logo"):
        return self.ops.post(
            self.url(), {field: SimpleUploadedFile(name, data)}, format="multipart"
        )

    def test_logo_off_payload_null_then_on(self):
        job = enqueue_print_job(tenant=self.tenant, kind="bill", payload={"x": 1})
        self.assertIsNone(job.payload["logo"])
        kot = enqueue_print_job(tenant=self.tenant, kind="kot", payload={"x": 1})
        self.assertNotIn("logo", kot.payload)

        res = self.upload(_png(120, 40))
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"]["width_px"], 120)
        self.assertFalse(res.data["data"]["bill_logo_enabled"])
        self.assertTrue(res.data["data"]["bill_logo_url"].startswith("http"))
        # Uploaded but off → still null.
        self.tenant.refresh_from_db()
        self.assertIsNone(
            enqueue_print_job(tenant=self.tenant, kind="bill", payload={}).payload["logo"]
        )
        res = self.ops.patch(self.url(), {"bill_logo_enabled": True}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.tenant.refresh_from_db()
        job = enqueue_print_job(tenant=self.tenant, kind="bill", payload={}, station=self.receipt)
        self.assertEqual(job.payload["logo"]["width_px"], 120)
        self.assertTrue(job.payload["logo"]["url"].startswith("/"))
        PrintJob.objects.exclude(pk=job.pk).delete()
        cache.clear()
        polled = self.poll("counter").data["data"]
        self.assertEqual(len(polled), 1)
        self.assertTrue(polled[0]["payload"]["logo"]["url"].startswith("http://testserver/"))
        self.assertTrue(
            AuditLog.objects.filter(action="print.bill_logo.update", tenant=self.tenant).exists()
        )
        res = self.upload(_png(60, 30), "b.jpg", field="image")  # older field name; replaces
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"]["width_px"], 60)
        res = self.ops.get(self.url())
        self.assertEqual(res.data["data"]["bill_logo_enabled"], True)
        res = self.ops.delete(self.url())
        self.assertEqual(res.data["data"], {"bill_logo_url": None, "bill_logo_enabled": False, "width_px": None})

    def test_rejects(self):
        self.assertEqual(self.upload(b"x" * (301 * 1024)).status_code, 400)
        self.assertEqual(self.upload(_png(fmt="GIF"), "a.gif").status_code, 400)
        self.assertEqual(self.upload(_png(fmt="WEBP"), "a.webp").status_code, 400)
        self.assertEqual(self.ops.patch(self.url(), {"bill_logo_enabled": True}, format="json").status_code, 400)
        self.assertEqual(self.ops.patch(self.url(), {"bill_logo_enabled": "yes"}, format="json").status_code, 400)
        owner = APIClient()
        owner.credentials(HTTP_AUTHORIZATION=f"Token {self.owner_tok}")
        self.assertEqual(owner.get(self.url()).status_code, 403)


class ReprintEventTests(_Base):
    url = "/api/v1/print-jobs/agent/reprint-event/"

    def post(self, body, auth=None):
        return self.client.post(self.url, body, format="json", **(auth or self.agent_auth))

    def test_recorded_and_audited(self):
        job = self.job(status="printed")
        res = self.post({"agent_id": "counter", "job_id": str(job.id)})
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.data["data"], {"recorded": True})
        audit = AuditLog.objects.get(action="print.agent.reprint_last")
        self.assertEqual(audit.tenant, self.tenant)
        self.assertEqual(audit.payload["job_id"], str(job.id))
        self.assertEqual(audit.payload["agent_id"], "counter")

    def test_errors(self):
        theirs = PrintJob.objects.create(tenant=self.other, kind="bill", status="printed")
        kot = self.job(kind="kot", status="printed")
        mine = self.job(status="printed")
        self.assertEqual(self.post({"agent_id": "counter", "job_id": str(theirs.id)}).status_code, 404)
        self.assertEqual(self.post({"agent_id": "counter", "job_id": str(kot.id)}).status_code, 404)
        self.assertEqual(self.post({"agent_id": "nobody", "job_id": str(mine.id)}).status_code, 404)
        self.assertEqual(self.post({"agent_id": "counter", "job_id": "nope"}).status_code, 400)
        self.assertEqual(
            self.post({"agent_id": "counter", "job_id": str(mine.id)}, self.staff(self.owner_tok)).status_code,
            403,
        )
        self.assertFalse(AuditLog.objects.filter(action="print.agent.reprint_last").exists())


class PaperUseTests(_Base):
    def test_report(self):
        for mm, kind in ((100, "bill"), (150, "bill"), (50, "kot")):
            self.job(kind=kind, status="printed", paper_used_mm=mm, printed_at=timezone.now())
        PrintJob.objects.create(
            tenant=self.other, kind="bill", status="printed", claimed_by="counter",
            paper_used_mm=9999, printed_at=timezone.now(),
        )
        res = self.client.get("/api/v1/print-jobs/paper-use/?days=7", **self.staff(self.owner_tok))
        self.assertEqual(res.status_code, 200, res.content)
        row = next(r for r in res.data["data"] if r["agent_id"] == "counter")
        self.assertEqual(row["name"], "Counter")
        self.assertEqual(len(row["days"]), 7)
        today = row["days"][-1]
        self.assertEqual((today["slips"], today["bills"], today["metres"]), (3, 2, 0.3))
        self.assertEqual(row["rolls_used"], round(0.3 / 50, 2))
        res = self.ops.get(f"/api/v1/ops/tenants/{self.tenant.id}/paper-use/?days=3")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(len(res.data["data"][0]["days"]), 3)

    def test_permissions_and_days(self):
        url = "/api/v1/print-jobs/paper-use/"
        self.assertEqual(self.client.get(url, **self.staff(self.cash_tok)).status_code, 403)
        self.assertEqual(self.client.get(url + "?days=0", **self.staff(self.owner_tok)).status_code, 400)
        self.assertEqual(self.client.get(url + "?days=x", **self.staff(self.owner_tok)).status_code, 400)
        self.assertEqual(self.ops.get(f"/api/v1/ops/tenants/{self.tenant.id}/paper-use/?days=40").status_code, 400)
