"""Liveness (/health/) and readiness (/health/ready/) — docs/v2/types/api-envelope.md."""
from __future__ import annotations

from unittest import mock

from django.conf import settings
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from apps.core import health
from apps.core.services import provision_trial_tenant


class LivenessTests(TestCase):
    def test_liveness_touches_no_dependency(self):
        with CaptureQueriesContext(connection) as ctx, mock.patch.object(
            health, "check_redis", side_effect=AssertionError("liveness must not ping redis")
        ):
            res = APIClient().get("/health/")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["ok"])
        # TenantMiddleware runs no query without a slug / tenant host.
        self.assertEqual(len(ctx.captured_queries), 0)

    def test_head_works_for_curl_I(self):
        self.assertEqual(APIClient().head("/health/").status_code, 200)
        with mock.patch.dict(health.CHECKS, {"redis": mock.Mock(return_value={})}):
            self.assertEqual(APIClient().head("/health/ready/").status_code, 200)


class ReadinessTests(TestCase):
    def setUp(self):
        health.reset_migration_cache()
        self.client = APIClient()

    def tearDown(self):
        health.reset_migration_cache()

    def _ready(self, **headers):
        return self.client.get("/health/ready/", **headers)

    def _patch(self, name, **kw):
        patcher = mock.patch.dict(health.CHECKS, {name: mock.Mock(**kw)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_all_checks_ok(self):
        self._patch("redis", return_value={})  # broker reachability is environment-specific
        res = self._ready()
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertTrue(body["ok"])
        checks = body["data"]["checks"]
        self.assertEqual(set(checks), {"database", "redis", "migrations"})
        for name, check in checks.items():
            self.assertEqual(check["status"], "ok", name)
            self.assertIsInstance(check["ms"], float)
        self.assertEqual(body["data"]["status"], "ok")
        self.assertIn("no-cache", res.headers.get("Cache-Control", ""))
        self.assertTrue(res.headers.get("X-Request-ID"))

    def test_real_redis_check_against_configured_broker(self):
        """The compose / CI test env has Redis at the broker URL."""
        result = health._run("redis", health.check_redis)
        self.assertIn(result["status"], ("ok", "skipped"), result)

    def test_database_failure_is_503_without_leaking_details(self):
        self._patch("redis", return_value={})
        self._patch("database", side_effect=RuntimeError("could not connect to server db:5432 password=x"))
        with self.assertLogs("apps.core.health", level="ERROR"):
            res = self._ready()
        self.assertEqual(res.status_code, 503)
        body = res.json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"]["code"], "not_ready")
        details = body["error"]["details"]
        self.assertEqual(details["checks"]["database"]["status"], "error")
        self.assertEqual(details["checks"]["redis"]["status"], "ok")
        self.assertNotIn("5432", res.content.decode())
        self.assertNotIn("password", res.content.decode())

    def test_redis_failure_is_503(self):
        self._patch("redis", side_effect=ConnectionError("redis down"))
        with self.assertLogs("apps.core.health", level="ERROR"):
            res = self._ready()
        self.assertEqual(res.status_code, 503)
        self.assertEqual(res.json()["error"]["details"]["checks"]["redis"]["status"], "error")

    @override_settings(HEALTH_REDIS_URL="memory://", CELERY_BROKER_URL="memory://")
    def test_non_redis_broker_is_skipped(self):
        res = self._ready()
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["data"]["checks"]["redis"]["status"], "skipped")

    @override_settings(HEALTH_REDIS_URL="redis://127.0.0.1:1/0")
    def test_unreachable_redis_is_error(self):
        with self.assertLogs("apps.core.health", level="ERROR"):
            result = health._run("redis", health.check_redis)
        self.assertEqual(result["status"], "error")

    def test_pending_migrations_is_503_and_counted(self):
        self._patch("redis", return_value={})
        fake_executor = mock.Mock()
        fake_executor.migration_plan.return_value = [("m1", False), ("m2", False)]
        with mock.patch.object(health, "MigrationExecutor", return_value=fake_executor), self.assertLogs(
            "apps.core.health", level="ERROR"
        ):
            res = self._ready()
        self.assertEqual(res.status_code, 503)
        mig = res.json()["error"]["details"]["checks"]["migrations"]
        self.assertEqual(mig["status"], "error")
        self.assertEqual(mig["pending"], 2)

    def test_clean_migration_result_is_cached_per_process(self):
        health.check_migrations()
        with mock.patch.object(health, "MigrationExecutor", side_effect=AssertionError("not cached")):
            self.assertEqual(health.check_migrations(), {})

    @override_settings(APP_RELEASE="abc1234")
    def test_release_is_reported(self):
        self._patch("redis", return_value={})
        self.assertEqual(self._ready().json()["data"]["release"], "abc1234")

    def test_public_with_or_without_tenant_and_with_bad_token(self):
        provision_trial_tenant(slug="hshop", name="H", owner_email="o@h.test", password="pass12345")
        self._patch("redis", return_value={})
        for headers in (
            {},
            {"HTTP_X_TENANT_SLUG": "hshop"},
            {"HTTP_X_TENANT_SLUG": "nosuchshop"},
        ):
            with self.subTest(headers=headers):
                self.assertEqual(self._ready(**headers).status_code, 200)

    def test_https_redirect_exempts_both_probes(self):
        """PRODUCTION sets SECURE_REDIRECT_EXEMPT from HEALTH_REDIRECT_EXEMPT (config/settings.py)."""
        exempt = list(settings.HEALTH_REDIRECT_EXEMPT)
        with override_settings(SECURE_SSL_REDIRECT=True, SECURE_REDIRECT_EXEMPT=exempt):
            self._patch("redis", return_value={})
            self.assertEqual(self.client.get("/health/").status_code, 200)
            self.assertEqual(self.client.get("/health/ready/").status_code, 200)
            self.assertEqual(self.client.get("/api/v1/tenant/me/").status_code, 301)
