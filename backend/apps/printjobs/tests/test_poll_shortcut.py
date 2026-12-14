"""Poll shortcut: an idle shop answers a known print app from the cache (print-jobs.md
§ Poll shortcut)."""
from __future__ import annotations

from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from apps.core.services import provision_trial_tenant
from apps.printjobs.models import PrintAgent, PrintJob
from apps.printjobs.services import (
    _poll_agent_key,
    enqueue_print_job,
    retry_print_jobs,
)
from apps.printjobs.tokens import ensure_print_agent_token

# What every request costs before the view (middleware: tenant from X-Tenant-Slug + its
# branch; PrintAgent token): all a shortcut answer may cost. A full poll is ~10 (3 writes).
SHORTCUT_MAX_QUERIES = 3


class PollShortcutTests(TestCase):
    slug = "shortcutcafe"

    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug=self.slug,
            name="Shortcut Cafe",
            owner_email=f"owner@{self.slug}.test",
            password="pass12345",
        )
        self.client = APIClient()
        self.agent_auth = {
            "HTTP_X_TENANT_SLUG": self.slug,
            "HTTP_AUTHORIZATION": f"PrintAgent {ensure_print_agent_token(self.tenant)}",
        }

    def poll(self, agent_id="counter-pc"):
        query = f"status=pending&limit=10&agent_id={agent_id}&kinds=bill,kot"
        with CaptureQueriesContext(connection) as ctx:
            res = self.client.get(f"/api/v1/print-jobs/?{query}", **self.agent_auth)
        self.assertEqual(res.status_code, 200, res.content)
        self.sql = [q["sql"] for q in ctx.captured_queries]
        return res.json()["data"], len(ctx.captured_queries)  # quick answer: plain JSON

    def job(self, kind=PrintJob.Kind.BILL):
        return enqueue_print_job(tenant=self.tenant, kind=kind, payload={"lines": []})

    def last_poll_at(self, agent_id="counter-pc"):
        return PrintAgent.objects.get(tenant=self.tenant, agent_id=agent_id).last_poll_at

    def test_idle_shop_answers_from_cache(self):
        jobs, full = self.poll()
        self.assertEqual(jobs, [])
        seen = self.last_poll_at()
        jobs, quick = self.poll()
        self.assertEqual(jobs, [])
        self.assertLessEqual(quick, SHORTCUT_MAX_QUERIES, "\n".join(self.sql))
        self.assertLess(quick, full)
        self.assertEqual(self.last_poll_at(), seen)  # no write either

    def test_new_job_ends_the_shortcut(self):
        self.poll()
        job = self.job()
        jobs, _ = self.poll()
        self.assertEqual([j["id"] for j in jobs], [str(job.id)])

    def test_retried_job_ends_the_shortcut(self):
        job = self.job()
        self.poll()  # claims it
        PrintJob.objects.filter(pk=job.pk).update(status=PrintJob.Status.FAILED)
        self.poll()  # idle now
        retry_print_jobs(tenant=self.tenant, job_ids=[job.id])
        jobs, _ = self.poll()
        self.assertEqual([j["id"] for j in jobs], [str(job.id)])

    def test_job_for_another_printer_keeps_full_polls(self):
        self.job(kind=PrintJob.Kind.Z_REPORT)  # this app does not print Z reports
        self.poll()
        jobs, count = self.poll()
        self.assertEqual(jobs, [])
        self.assertGreater(count, SHORTCUT_MAX_QUERIES)

    def test_full_poll_again_after_recheck_window(self):
        self.poll()
        PrintAgent.objects.filter(tenant=self.tenant).update(last_poll_at=None)
        cache.delete(_poll_agent_key(self.tenant.id, "counter-pc"))  # window over
        _, count = self.poll()
        self.assertGreater(count, SHORTCUT_MAX_QUERIES)
        self.assertIsNotNone(self.last_poll_at())

    def test_each_app_runs_its_own_first_full_poll(self):
        self.poll("counter-pc")
        _, count = self.poll("kitchen-pc")
        self.assertGreater(count, SHORTCUT_MAX_QUERIES)
        self.assertIsNotNone(self.last_poll_at("kitchen-pc"))

    def test_app_without_identity_always_full(self):
        self.poll()
        with CaptureQueriesContext(connection) as ctx:
            res = self.client.get("/api/v1/print-jobs/?status=pending", **self.agent_auth)
        self.assertEqual(res.status_code, 200)
        self.assertGreater(len(ctx.captured_queries), SHORTCUT_MAX_QUERIES)

    def test_job_made_pending_again_on_commit(self):
        self.poll()
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            self.job()
        self.assertTrue(callbacks)  # the stamp changes again once the row is committed

    def test_cache_down_falls_back_to_full_poll(self):
        self.poll()
        job = self.job()
        with mock.patch.object(cache, "get_many", side_effect=ConnectionError("redis down")):
            jobs, _ = self.poll()
        self.assertEqual([j["id"] for j in jobs], [str(job.id)])
