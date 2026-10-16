"""Ops settings: Sentry scrubbing / gating, media serving, upload caps (docs/v2/OPS.md)."""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock, skipUnless

from django.conf import settings
from django.test import SimpleTestCase, override_settings
from django.urls import clear_url_caches

from config import sentry as mm_sentry

BACKEND = Path(__file__).resolve().parents[2]
PROBES = Path(__file__).resolve().parent

try:  # the dev container may predate the dependency (imports are lazy on purpose)
    import sentry_sdk  # noqa: F401

    HAS_SENTRY = True
except ImportError:
    HAS_SENTRY = False

_CLEAN_ENV_KEYS = (
    "SENTRY_DSN",
    "SENTRY_ENVIRONMENT",
    "SENTRY_RELEASE",
    "APP_RELEASE",
    "SENTRY_TRACES_SAMPLE_RATE",
    "DJANGO_SERVE_MEDIA",
    "DJANGO_PRODUCTION",
)


def run_probe(script: str, *args: str, env: dict | None = None) -> dict:
    base = {k: v for k, v in os.environ.items() if k not in _CLEAN_ENV_KEYS}
    base["PYTHONDONTWRITEBYTECODE"] = "1"
    base["PYTHONPATH"] = str(BACKEND)  # a script's own dir, not cwd, lands on sys.path
    base.update(env or {})
    out = subprocess.run(
        [sys.executable, str(PROBES / script), *args],
        cwd=BACKEND,
        env=base,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if out.returncode != 0:
        raise AssertionError(f"{script} failed:\n{out.stderr[-3000:]}")
    return json.loads(out.stdout.strip().splitlines()[-1])


class ScrubEventTests(SimpleTestCase):
    def _event(self):
        return {
            "request": {
                "url": "https://api.meelmate.in/api/v1/auth/handoff/?code=abc123&x=1",
                "query_string": "token=deadbeef&page=2&mmcode=zzz",
                "headers": {
                    "Authorization": "Token 0123456789abcdef0123",
                    "X-Manager-Approval": "appr_secret_value",
                    "X-Tenant-Slug": "democafe",
                    "Cookie": "sessionid=s; csrftoken=c",
                    "X-CSRFToken": "c",
                    "X-Request-ID": "rid-1",
                },
                "cookies": {"sessionid": "s"},
                "data": {
                    "email": "owner@x.test",
                    "password": "hunter2",
                    "pin": "1234",
                    "manager_pin": "9999",
                    "new_pin": "1111",
                    "code": "one-time",
                    "branch_code": "MAIN",
                    "currency_code": "INR",
                    "lines": [{"qty": 2, "approval_token": "t"}],
                    "shipping": "keep me",
                },
            },
            "extra": {"api_key": "k", "client_secret": "s", "invoice_no": "INV-1"},
            "contexts": {"celery": {"task": "x", "kwargs": {"password": "p"}}},
            "breadcrumbs": {
                "values": [
                    {"category": "httplib", "data": {"Authorization": "Bearer abcdefghijklmnop"}},
                    {"message": "login with Token abcdefghijklmnop1234"},
                ]
            },
            "exception": {
                "values": [
                    {
                        "value": "bad header PrintAgent abcdefghijklmnop",
                        "stacktrace": {"frames": [{"vars": {"pin": "1234", "qty": 1}}]},
                    }
                ]
            },
            "logentry": {"message": "auth %s", "params": ["x"], "formatted": "Token abcdefghijk123"},
            "user": {"id": 7, "email": "owner@x.test", "ip_address": "1.2.3.4", "username": "o"},
        }

    def test_credentials_are_removed_everywhere(self):
        ev = mm_sentry.scrub_event(self._event())
        req = ev["request"]
        F = mm_sentry.FILTERED
        self.assertEqual(req["headers"]["Authorization"], F)
        self.assertEqual(req["headers"]["X-Manager-Approval"], F)
        self.assertEqual(req["headers"]["Cookie"], F)
        self.assertEqual(req["headers"]["X-CSRFToken"], F)
        self.assertNotIn("cookies", req)
        for key in ("password", "pin", "manager_pin", "new_pin", "code"):
            self.assertEqual(req["data"][key], F, key)
        self.assertEqual(req["data"]["lines"][0]["approval_token"], F)
        self.assertNotIn("deadbeef", req["query_string"])
        self.assertNotIn("zzz", req["query_string"])
        self.assertIn("page=2", req["query_string"])
        self.assertNotIn("abc123", req["url"])
        self.assertEqual(ev["extra"]["api_key"], F)
        self.assertEqual(ev["extra"]["client_secret"], F)
        self.assertEqual(ev["contexts"]["celery"]["kwargs"]["password"], F)
        self.assertNotIn("abcdefghijklmnop", str(ev["breadcrumbs"]))
        self.assertNotIn("abcdefghijklmnop", ev["exception"]["values"][0]["value"])
        self.assertEqual(ev["exception"]["values"][0]["stacktrace"]["frames"][0]["vars"]["pin"], F)
        self.assertNotIn("abcdefghijk123", ev["logentry"]["formatted"])
        self.assertEqual(ev["user"], {"id": 7})

    def test_non_sensitive_values_are_kept(self):
        ev = mm_sentry.scrub_event(self._event())
        data = ev["request"]["data"]
        self.assertEqual(data["branch_code"], "MAIN")
        self.assertEqual(data["currency_code"], "INR")
        self.assertEqual(data["shipping"], "keep me")
        self.assertEqual(data["lines"][0]["qty"], 2)
        self.assertEqual(ev["request"]["headers"]["X-Tenant-Slug"], "democafe")
        self.assertEqual(ev["extra"]["invoice_no"], "INV-1")
        self.assertEqual(ev["exception"]["values"][0]["stacktrace"]["frames"][0]["vars"]["qty"], 1)

    def test_header_pairs_list_form(self):
        out = mm_sentry.scrub([["Authorization", "Token x"], ["Accept", "json"]])
        self.assertEqual(out, [["Authorization", mm_sentry.FILTERED], ["Accept", "json"]])


class SentryGatingTests(SimpleTestCase):
    def test_off_by_default(self):
        self.assertEqual(settings.SENTRY_DSN, "")
        self.assertNotIn("config.sentry.SentryContextMiddleware", settings.MIDDLEWARE)

    def test_no_dsn_never_imports_the_sdk(self):
        out = run_probe("probe_settings.py", "--fake-sentry", "SENTRY_DSN", "MIDDLEWARE")
        self.assertEqual(out["SENTRY_DSN"], "")
        self.assertEqual(out["_sentry_init"], {})
        self.assertNotIn("config.sentry.SentryContextMiddleware", out["MIDDLEWARE"])

    def test_missing_sdk_is_a_warning_not_a_crash(self):
        with mock.patch.dict(sys.modules, {"sentry_sdk": None}), self.assertLogs("config.sentry", "WARNING"):
            ok = mm_sentry.init_sentry(dsn="https://k@o0.ingest.sentry.io/1", environment="t", release=None)
        self.assertFalse(ok)

    def test_dsn_env_enables_sentry_with_pii_off(self):
        out = run_probe(
            "probe_settings.py",
            "--fake-sentry",
            "MIDDLEWARE",
            env={
                "SENTRY_DSN": "https://public@o0.ingest.sentry.io/1",
                "SENTRY_ENVIRONMENT": "staging",
                "SENTRY_RELEASE": "abc123",
                "SENTRY_TRACES_SAMPLE_RATE": "0.25",
            },
        )
        init = out["_sentry_init"]
        self.assertEqual(out["MIDDLEWARE"][-1], "config.sentry.SentryContextMiddleware")
        self.assertIs(init["send_default_pii"], False)
        self.assertEqual(init["max_request_body_size"], "never")
        self.assertIs(init["include_local_variables"], False)
        self.assertEqual(init["traces_sample_rate"], 0.25)
        self.assertEqual(init["environment"], "staging")
        self.assertEqual(init["release"], "abc123")
        self.assertEqual(init["before_send"], "scrub_event")
        self.assertEqual(init["before_send_transaction"], "scrub_event")
        self.assertEqual(sorted(out["_sentry_integrations"]), ["celery", "django"])
        self.assertIn("django.security.DisallowedHost", init["ignored"])

    def test_traces_default_to_zero_and_environment_follows_production(self):
        out = run_probe(
            "probe_settings.py",
            "--fake-sentry",
            "--stub-local",
            env={
                "SENTRY_DSN": "https://public@o0.ingest.sentry.io/1",
                "DJANGO_PRODUCTION": "1",
                "DJANGO_SECRET_KEY": "probe-" + "k" * 60,
            },
        )
        self.assertEqual(out["_sentry_init"]["traces_sample_rate"], 0.0)
        self.assertEqual(out["_sentry_init"]["environment"], "production")

    @skipUnless(HAS_SENTRY, "sentry-sdk not installed in this image (rebuild the api image)")
    def test_real_sdk_end_to_end_scrubs_and_tags(self):
        out = run_probe(
            "probe_sentry_e2e.py",
            env={"SENTRY_DSN": "https://public@o0.ingest.sentry.io/1", "SENTRY_RELEASE": "e2e"},
        )
        self.assertEqual(out["status"], 500)
        events = [e for e in out["events"] if e.get("type") != "transaction"]
        self.assertTrue(events, "unhandled DRF error was not reported")
        raw = json.dumps(events)
        for secret in ("0123456789abcdef0123456789", "approval-secret", "qs-secret", "1234", '"pw"'):
            self.assertNotIn(secret, raw)
        ev = events[0]
        self.assertEqual(ev["tags"]["request_id"], "rid-e2e")
        self.assertEqual(ev["tags"]["tenant"], "-")
        self.assertEqual(ev["release"], "e2e")
        self.assertIn("kaboom", raw)


class MediaServingTests(SimpleTestCase):
    def _media_routes(self):
        import config.urls

        clear_url_caches()
        mod = importlib.reload(config.urls)
        return [p for p in mod.urlpatterns if "media" in str(getattr(p, "pattern", ""))]

    def tearDown(self):
        import config.urls

        importlib.reload(config.urls)
        clear_url_caches()

    def test_dev_serves_media(self):
        with override_settings(SERVE_MEDIA=True):
            self.assertEqual(len(self._media_routes()), 1)

    def test_production_does_not_serve_media(self):
        with override_settings(SERVE_MEDIA=False):
            self.assertEqual(self._media_routes(), [])

    def test_serve_media_defaults_to_not_production(self):
        prod = run_probe(
            "probe_settings.py",
            "--stub-local",
            "SERVE_MEDIA",
            "PRODUCTION",
            env={"DJANGO_PRODUCTION": "1", "DJANGO_SECRET_KEY": "probe-" + "k" * 60},
        )
        self.assertEqual((prod["SERVE_MEDIA"], prod["PRODUCTION"]), (False, True))
        escape = run_probe(
            "probe_settings.py",
            "--stub-local",
            "SERVE_MEDIA",
            env={
                "DJANGO_PRODUCTION": "1",
                "DJANGO_SECRET_KEY": "probe-" + "k" * 60,
                "DJANGO_SERVE_MEDIA": "1",
            },
        )
        self.assertIs(escape["SERVE_MEDIA"], True)
        dev = run_probe("probe_settings.py", "--stub-local", "SERVE_MEDIA")
        self.assertIs(dev["SERVE_MEDIA"], True)


class EnvOverrideTests(SimpleTestCase):
    def test_db_name_and_broker_env_overrides(self):
        out = run_probe(
            "probe_settings.py",
            "--stub-local",
            "DATABASES",
            "CELERY_BROKER_URL",
            "CELERY_RESULT_BACKEND",
            env={"DJANGO_DB_NAME": "restore_scratch", "CELERY_BROKER_URL": "redis://:pw@redis:6379/0"},
        )
        self.assertEqual(out["DATABASES"]["default"]["NAME"], "restore_scratch")
        self.assertEqual(out["CELERY_BROKER_URL"], "redis://:pw@redis:6379/0")
        self.assertEqual(out["CELERY_RESULT_BACKEND"], "redis://:pw@redis:6379/0")


class UploadCapTests(SimpleTestCase):
    def test_caps_are_explicit(self):
        self.assertEqual(settings.DATA_UPLOAD_MAX_MEMORY_SIZE, 10 * 1024 * 1024)
        self.assertEqual(settings.FILE_UPLOAD_MAX_MEMORY_SIZE, 5 * 1024 * 1024)
        self.assertEqual(settings.FILE_UPLOAD_PERMISSIONS, 0o644)
