"""Call audit round 1, deploy B (print-jobs.md § Idle answer before the shop lookup,
§ Lighter heartbeat): the print app's empty poll costs no database query, the heartbeat
costs ~8 instead of 19, and neither changes what the print app gets back."""
from __future__ import annotations

import hashlib
from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from apps.core.models import Tenant
from apps.core.services import provision_trial_tenant
from apps.printjobs.models import PrintAgent, PrintJob
from apps.printjobs.printer_health import heartbeat_extras
from apps.printjobs.serializers import PrintAgentSerializer
from apps.printjobs.services import agent_prints_labels, enqueue_print_job
from apps.printjobs.tests.test_printer_map import MapFixture
from apps.printjobs.tokens import ensure_print_agent_token, rotate_print_agent_token

POLL = "/api/v1/print-jobs/?status=pending&limit=10&agent_id=counter-pc&kinds=bill,kot"
HEARTBEAT = "/api/v1/print-jobs/agent/heartbeat/"
HEARTBEAT_MAX_QUERIES = 9  # was 19 for one printer (2026-12-12 measure)

BEAT = {
    "agent_id": "counter-pc",
    "device_label": "USB",
    "transport": "usb",
    "os_name": "windows",
    "agent_version": "1.3.0",
    "printer_status": "online",
    "meta": {"paper_mm": 80, "paper_sensor": "ok"},
}


class IdlePollBeforeShopLookupTests(TestCase):
    slug = "idlecafe"

    def setUp(self):
        cache.clear()
        self.tenant = provision_trial_tenant(
            slug=self.slug,
            name="Idle Cafe",
            owner_email=f"owner@{self.slug}.test",
            password="pass12345",
        )
        self.token = ensure_print_agent_token(self.tenant)
        self.client = APIClient()

    def auth(self, token=None, slug=None):
        return {
            "HTTP_X_TENANT_SLUG": slug or self.slug,
            "HTTP_AUTHORIZATION": f"PrintAgent {token or self.token}",
        }

    def poll(self, url=POLL, **auth):
        with CaptureQueriesContext(connection) as ctx:
            res = self.client.get(url, **(auth or self.auth()))
        return res, len(ctx.captured_queries)

    def test_idle_poll_costs_no_query(self):
        res, full = self.poll()
        self.assertEqual(res.status_code, 200)
        res, quick = self.poll()
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertEqual(body["data"], [])
        self.assertTrue(body["ok"])
        self.assertTrue(body["meta"]["request_id"])
        self.assertEqual(quick, 0)
        self.assertGreater(full, 0)

    def test_request_id_is_echoed(self):
        self.poll()
        res = self.client.get(POLL, HTTP_X_REQUEST_ID="rid-123", **self.auth())
        self.assertEqual(res.json()["meta"]["request_id"], "rid-123")
        self.assertEqual(res["X-Request-ID"], "rid-123")

    def test_raw_token_never_stored(self):
        self.poll()
        stored = cache.get(f"mm:pj:agauth:{self.slug}")
        self.assertEqual(stored["h"], hashlib.sha256(self.token.encode()).hexdigest())
        self.assertNotIn(self.token, str(stored))

    def test_wrong_token_is_refused(self):
        self.poll()
        res, _ = self.poll(**self.auth(token="0" * 64))
        self.assertEqual(res.status_code, 401)

    def test_rotated_token_is_refused_at_once(self):
        self.poll()
        old = self.token
        self.tenant.refresh_from_db()
        new = rotate_print_agent_token(self.tenant, force=True)
        res, _ = self.poll(**self.auth(token=old))
        self.assertEqual(res.status_code, 401)
        res, _ = self.poll(**self.auth(token=new))
        self.assertEqual(res.status_code, 200)

    def test_suspended_shop_is_refused_at_once(self):
        self.poll()
        shop = Tenant.objects.get(pk=self.tenant.pk)
        shop.status = Tenant.Status.SUSPENDED
        shop.save(update_fields=["status"])
        res, _ = self.poll()
        self.assertEqual(res.status_code, 403)

    def test_waiting_job_goes_the_full_way(self):
        self.poll()
        job = enqueue_print_job(tenant=self.tenant, kind=PrintJob.Kind.BILL, payload={"lines": []})
        res, count = self.poll()
        self.assertEqual([j["id"] for j in res.json()["data"]], [str(job.id)])
        self.assertGreater(count, 0)

    def test_token_of_another_shop_goes_the_full_way(self):
        other = provision_trial_tenant(
            slug="othercafe", name="Other", owner_email="o@othercafe.test", password="pass12345"
        )
        self.poll()
        res, _ = self.poll(**self.auth(token=ensure_print_agent_token(other)))
        self.assertIn(res.status_code, (401, 403))

    def test_other_queries_go_the_full_way(self):
        self.poll()
        for url in (
            "/api/v1/print-jobs/?status=failed&agent_id=counter-pc",
            "/api/v1/print-jobs/?status=pending",  # no agent_id
            f"/api/v1/print-jobs/?status=pending&agent_id=counter-pc&order={self.tenant.id}",
        ):
            _, count = self.poll(url)
            self.assertGreater(count, 0, url)

    def test_staff_login_goes_the_full_way(self):
        self.poll()
        res, count = self.poll(HTTP_X_TENANT_SLUG=self.slug, HTTP_AUTHORIZATION="Token abc")
        self.assertEqual(res.status_code, 401)
        self.assertGreater(count, 0)

    def test_cache_down_goes_the_full_way(self):
        self.poll()
        with mock.patch.object(cache, "get", side_effect=ConnectionError("redis down")):
            res, count = self.poll()
        self.assertEqual(res.status_code, 200)
        self.assertGreater(count, 0)

    def test_agent_token_auth_reuses_the_shop_from_the_slug(self):
        """Full path: the shop is looked up once (middleware), not again by token."""
        with CaptureQueriesContext(connection) as ctx:
            res = self.client.post(HEARTBEAT, BEAT, format="json", **self.auth())
        self.assertEqual(res.status_code, 200)
        tenant_reads = [q for q in ctx.captured_queries if 'FROM "core_tenant"' in q["sql"]]
        self.assertEqual(len(tenant_reads), 1, [q["sql"][:120] for q in tenant_reads])


class LighterHeartbeatTests(MapFixture):
    slug = "beatcafe"

    def beat(self, agent_id="counter-pc", **extra):
        with CaptureQueriesContext(connection) as ctx:
            res = self.client.post(
                HEARTBEAT, {**BEAT, "agent_id": agent_id, **extra}, format="json", **self.agent_auth
            )
        self.assertEqual(res.status_code, 200, res.content)
        self.sql = [q["sql"] for q in ctx.captured_queries]
        return res.json()["data"], len(ctx.captured_queries)

    def old_reply(self, agent_id):
        """The reply as the old heartbeat built it, from a fresh row (no shared loads)."""
        agent = PrintAgent.objects.get(tenant=self.tenant, agent_id=agent_id)
        return {
            **PrintAgentSerializer(agent).data,
            "prints": agent_prints_labels(agent),
            **heartbeat_extras(self.tenant, PrintAgent.objects.get(pk=agent.pk)),
        }

    def assert_same_reply(self, agent_id):
        data, _ = self.beat(agent_id)
        old = self.old_reply(agent_id)
        for key, value in old.items():
            if key in ("last_seen", "updated_at"):
                continue  # the next beat moved them
            self.assertEqual(data[key], _plain(value), key)

    def test_steady_heartbeat_query_count(self):
        self.beat()
        _, count = self.beat()
        self.assertLessEqual(count, HEARTBEAT_MAX_QUERIES, "\n".join(s[:140] for s in self.sql))

    def test_query_count_does_not_grow_with_printers(self):
        for agent_id in ("counter-pc", "kitchen-pc", "bar-pc"):
            self.beat(agent_id)
        _, count = self.beat()
        self.assertLessEqual(count, HEARTBEAT_MAX_QUERIES)

    def test_reply_matches_the_old_builder(self):
        for agent_id in ("counter-pc", "kitchen-pc", "bar-pc"):
            self.beat(agent_id)
        self.assert_same_reply("counter-pc")
        counter, kitchen = (
            PrintAgent.objects.get(tenant=self.tenant, agent_id=a) for a in ("counter-pc", "kitchen-pc")
        )
        self.put_map({"printers": [
            self.tick(counter, bills=True, cash_drawer=True),
            self.tick(kitchen, kot=True),
            self.tick(PrintAgent.objects.get(tenant=self.tenant, agent_id="bar-pc")),
        ]})
        for agent_id in ("counter-pc", "kitchen-pc", "bar-pc"):
            self.assert_same_reply(agent_id)

    def test_unchanged_fields_are_not_rewritten(self):
        self.beat()
        self.beat()
        update = [s for s in self.sql if s.startswith('UPDATE "printjobs_printagent"')]
        self.assertEqual(len(update), 1)
        self.assertIn('"last_seen"', update[0])
        self.assertNotIn('"device_label"', update[0])
        self.assertNotIn('"kot_buzzer"', update[0])

    def test_changed_fields_are_saved(self):
        self.beat()
        self.beat(device_label="USB 2", printer_status="offline", meta={"printer_error": "No paper"})
        agent = PrintAgent.objects.get(tenant=self.tenant, agent_id="counter-pc")
        self.assertEqual(agent.device_label, "USB 2")
        self.assertEqual(agent.printer_status, "offline")
        self.assertEqual(agent.meta, {"printer_error": "No paper"})

    def test_superadmin_change_between_beats_is_kept(self):
        self.beat()
        PrintAgent.objects.filter(tenant=self.tenant, agent_id="counter-pc").update(
            kot_buzzer=True, prints_nothing=True
        )
        data, _ = self.beat()
        self.assertTrue(data["kot_buzzer"])
        self.assertTrue(data["prints_nothing"])
        agent = PrintAgent.objects.get(tenant=self.tenant, agent_id="counter-pc")
        self.assertTrue(agent.kot_buzzer)

    def test_paper_out_then_ok_still_starts_a_new_roll(self):
        self.beat(meta={"paper_sensor": "out"})
        before = PrintAgent.objects.get(tenant=self.tenant, agent_id="counter-pc").roll_started_at
        self.beat(meta={"paper_sensor": "ok"})
        after = PrintAgent.objects.get(tenant=self.tenant, agent_id="counter-pc").roll_started_at
        self.assertIsNotNone(after)
        self.assertNotEqual(before, after)


def _plain(value):
    """DRF ReturnDict / lazy strings → what JSON gives back."""
    import json

    from rest_framework.utils.encoders import JSONEncoder

    return json.loads(json.dumps(value, cls=JSONEncoder))
