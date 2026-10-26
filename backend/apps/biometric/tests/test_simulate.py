"""``manage.py biometric_simulate`` and driver settings validation — biometric.md (2026-10-27)."""
from __future__ import annotations

import io
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import urlparse

from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from apps.biometric.drivers import validate_settings, zk_adms
from apps.biometric.models import AttendanceDevice, AttendanceEvent, DeviceCommand, DeviceUser
from apps.biometric.services import claim_device, set_device_user_id
from apps.biometric.tests.test_biometric import local, make_shop
from apps.core.models import StaffShift, User

URLOPEN = "apps.biometric.management.commands.biometric_simulate.urlrequest.urlopen"


class _Reply:
    def __init__(self, status: int, body: bytes):
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _ToTestClient:
    """Stands in for ``urlopen``: sends each request to the Django test client."""

    def __init__(self):
        self.client = APIClient()
        self.calls: list[tuple[str, str, bytes]] = []

    def __call__(self, req, timeout=None):
        url = urlparse(req.full_url)
        body = req.data or b""
        self.calls.append((req.get_method(), url.path, body))
        res = self.client.generic(req.get_method(), f"{url.path}?{url.query}", body, content_type="text/plain")
        if res.status_code >= 400:
            raise HTTPError(req.full_url, res.status_code, "refused", hdrs=None, fp=io.BytesIO(res.content))
        return _Reply(res.status_code, res.content)


def simulate(*args) -> str:
    out = io.StringIO()
    call_command("biometric_simulate", *args, stdout=out)
    return out.getvalue()


class SimulateCommandTests(TestCase):
    def setUp(self):
        cache.clear()
        self.tenant = make_shop("simcafe")
        self.anu = User.objects.create_user(tenant=self.tenant, login_name="anu", password="pass12345")

    def test_full_device_conversation_against_the_server(self):
        device = claim_device(tenant=self.tenant, serial="SIMDEV01")  # queues query_users
        device.apply_from = local(2026, 10, 1, 0, 0)
        device.save(update_fields=["apply_from"])
        set_device_user_id(tenant=self.tenant, user=self.anu, device_user_id="7")
        fake = _ToTestClient()
        with mock.patch(URLOPEN, fake):
            out = simulate(
                "--base-url", "http://localhost:8000/", "--serial", "simdev01",
                "--users", "7:Anu,8:Rafi", "--punch", "7@2026-10-14T09:00", "--punch", "9",
            )
        self.assertEqual(
            [(m, p) for m, p, _ in fake.calls],
            [("GET", "/iclock/cdata"), ("POST", "/iclock/cdata"), ("POST", "/iclock/cdata"),
             ("GET", "/iclock/getrequest"), ("POST", "/iclock/devicecmd")],
        )
        self.assertIn(b"7\t2026-10-14 09:00:00\t0\t1\t0\n", fake.calls[2][2])
        self.assertIn("→ GET http://localhost:8000/iclock/cdata?SN=SIMDEV01&options=all", out)
        self.assertIn("← 200", out)
        self.assertIn("GET OPTION FROM: SIMDEV01", out)

        self.assertEqual(
            sorted(DeviceUser.objects.filter(device=device).values_list("device_user_id", "name")),
            [("7", "Anu"), ("8", "Rafi")],
        )
        applied = AttendanceEvent.objects.get(device_user_id="7")
        self.assertEqual((applied.status, applied.punch_at), ("applied", local(2026, 10, 14, 9, 0)))
        self.assertEqual(StaffShift.objects.get(user=self.anu).source, "biometric")
        # Default time = the server's shop-local ServerTime → a fresh, valid punch.
        self.assertEqual(AttendanceEvent.objects.get(device_user_id="9").status, "unlinked")
        cmd = DeviceCommand.objects.get(device=device, kind="query_users")
        self.assertEqual((cmd.status, cmd.return_code), ("done", 0))

    def test_unknown_serial_becomes_pending_and_stops(self):
        fake = _ToTestClient()
        with mock.patch(URLOPEN, fake):
            out = simulate("--base-url", "http://127.0.0.1:8000", "--serial", "NEWDEV01", "--punch", "7")
        self.assertEqual(len(fake.calls), 1)
        self.assertIn("← 403", out)
        self.assertIn("pending device", out)
        self.assertEqual(AttendanceDevice.objects.get(serial_number="NEWDEV01").status, "pending")
        self.assertFalse(AttendanceEvent.objects.exists())

    def test_remote_server_is_a_dry_run_without_yes(self):
        def refuse(*a, **kw):
            raise AssertionError("nothing may be sent")

        with mock.patch(URLOPEN, refuse):
            out = simulate("--base-url", "https://api.meelmate.in", "--serial", "DRYDEV01", "--users", "7:Anu", "--punch", "7")
        self.assertIn("Dry run", out)
        self.assertIn("→ POST https://api.meelmate.in/iclock/cdata?SN=DRYDEV01&table=ATTLOG", out)
        self.assertFalse(AttendanceDevice.objects.exists())

        sent = mock.MagicMock(side_effect=HTTPError("u", 403, "refused", hdrs=None, fp=io.BytesIO(b"Device not registered")))
        with mock.patch(URLOPEN, sent):
            out = simulate("--base-url", "https://staging.example.test", "--serial", "DRYDEV01", "--yes")
        self.assertEqual(sent.call_count, 1)
        self.assertNotIn("Dry run", out)

    def test_bad_arguments(self):
        for args in (
            ["--base-url", "ftp://localhost", "--serial", "SIMDEV01"],
            ["--base-url", "http://localhost", "--serial", "x"],
            ["--base-url", "http://localhost", "--serial", "SIMDEV01", "--punch", "7@14-10-2026 09:00"],
            ["--base-url", "http://localhost", "--serial", "SIMDEV01", "--punch", "7 8"],
            ["--base-url", "http://localhost", "--serial", "SIMDEV01", "--users", "a b:Anu"],
            ["--base-url", "http://localhost", "--serial", "SIMDEV01", "--tz", "Mars/Base"],
        ):
            with self.subTest(args=args), self.assertRaises(CommandError):
                simulate(*args)


class ValidateSettingsTests(SimpleTestCase):
    def test_defaults_and_empty_are_valid(self):
        self.assertEqual(zk_adms.validate_settings({}), [])
        self.assertEqual(zk_adms.validate_settings(zk_adms.DEFAULTS), [])
        self.assertEqual(validate_settings("zk_adms", {"options": {"ServerTime": None}, "commands_per_poll": None}), [])

    def test_errors_name_the_key(self):
        errors = zk_adms.validate_settings(
            {
                "bogus": 1,
                "options": {"1x": "a", "Ok": "a\nb", "Long": "x" * 301, "Num": 5},
                "commands": "CHECK",
                "line_ending": "\r",
                "upload_reply": "x" * 17,
                "commands_per_poll": True,  # bool is not a number here
                "command_resend_seconds": 5,
                "command_max_attempts": 21,
                "online_window_seconds": "600",
                "log_heartbeats": "yes",
            }
        )
        heads = sorted(e.split(":")[0] for e in errors)
        self.assertEqual(
            heads,
            sorted([
                "bogus", "options.1x", "options.Ok", "options.Long", "options.Num", "commands", "line_ending",
                "upload_reply", "commands_per_poll", "command_resend_seconds", "command_max_attempts",
                "online_window_seconds", "log_heartbeats",
            ]),
        )

    def test_shape_and_size(self):
        self.assertEqual(zk_adms.validate_settings([]), ["Must be an object"])
        self.assertEqual(zk_adms.validate_settings(None), ["Must be an object"])
        big = {"options": {f"K{i}": "x" * 290 for i in range(30)}}
        self.assertTrue(any(e.startswith("Too large") for e in zk_adms.validate_settings(big)))
        with self.assertRaises(ValueError):
            validate_settings("nope", {})
