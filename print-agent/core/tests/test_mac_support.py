"""Mac app logic (agent 0.6.0) without AppKit — run from print-agent/macos:

    python -m unittest discover -s tests -v

launchctl, subprocess, HTTP and clocks are fakes; ``MEELMATE_PRINT_HOME`` points every
path at a temp dir, so nothing touches the real install.
"""
from __future__ import annotations

import os
import plistlib
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if sys.platform == "win32":  # Mac only (launchd, IOBluetooth, POSIX file modes)
    raise unittest.SkipTest("Mac app tests")

from meelmate_print import mac_support as ms  # noqa: E402
from meelmate_print.config import load_config, read_raw, write_raw  # noqa: E402

EXE = "/Applications/MeelMate Print.app/Contents/MacOS/MeelMate Print"


class TempHome(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)
        self._env = mock.patch.dict(os.environ, {"MEELMATE_PRINT_HOME": str(self.home)})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()


class PathTests(TempHome):
    def test_test_home_isolates_every_path(self):
        for path in (ms.config_path(), ms.status_path(), ms.lock_path(), ms.log_path()):
            self.assertTrue(str(path).startswith(str(self.home)), path)

    def test_bundle_path(self):
        self.assertEqual(ms.bundle_path(EXE), Path("/Applications/MeelMate Print.app"))
        self.assertIsNone(ms.bundle_path("/usr/bin/python3"))

    def test_install_problem(self):
        self.assertEqual(ms.install_problem(Path("/Applications/MeelMate Print.app")), "")
        self.assertEqual(ms.install_problem(None), "")
        for bad in (
            "/private/var/folders/x/AppTranslocation/ABC/d/MeelMate Print.app",
            "/Volumes/MeelMate Print/MeelMate Print.app",
        ):
            self.assertIn("Applications", ms.install_problem(Path(bad)))


class ConfigEditTests(TempHome):
    def test_connection_then_bluetooth_keeps_other_keys_and_loads(self):
        raw = {"paper": 80, "kot_layout": {"default": {"copies": 2}}, "stations": ["kitchen"]}
        raw = ms.set_connection(raw, api_base="https://api.example.in/api/v1/", token=" tok ", agent_id="Counter Mac!")
        self.assertEqual(raw["transport"], "none")
        raw = ms.set_bluetooth_printer(raw, address="66:32:D8:85:FB:52", name="BlueTooth Printer")
        write_raw(ms.config_path(), raw)
        cfg = load_config(ms.config_path())
        self.assertEqual(cfg.api_base, "https://api.example.in/api/v1")
        self.assertEqual(cfg.token, "tok")
        self.assertEqual(cfg.agent_id, "counter-mac")
        self.assertEqual((cfg.transport, cfg.bluetooth.method, cfg.bluetooth.address),
                         ("bluetooth", "rfcomm", "66:32:D8:85:FB:52"))
        self.assertEqual(cfg.device_label, "BlueTooth Printer")
        self.assertEqual((cfg.paper_mm, cfg.stations), (80, ["kitchen"]))
        self.assertEqual(cfg.kot_layout, {"default": {"copies": 2}})
        self.assertNotIn("printer_check_seconds", raw)  # 1.2.4: the app's default (15 s)
        self.assertEqual(cfg.printer_check_seconds, 15)
        self.assertNotIn("poll_seconds", raw)  # 1.2.2: the app's default, not frozen in the file
        self.assertEqual(cfg.poll_seconds, 1)

    def test_saved_old_default_check_of_30_s_means_15_now(self):
        for saved, want in ((30, 15), (None, 15), (60, 60), (0, 0), (5, 5)):
            with self.subTest(saved=saved):
                raw = {"token": "tok", "transport": "none"}
                if saved is not None:
                    raw["printer_check_seconds"] = saved
                write_raw(ms.config_path(), raw)
                self.assertEqual(load_config(ms.config_path()).printer_check_seconds, want)

    def test_config_file_is_owner_only(self):
        write_raw(ms.config_path(), {"token": "secret"})
        mode = stat.S_IMODE(ms.config_path().stat().st_mode)
        self.assertEqual(mode, 0o600)
        self.assertEqual(read_raw(ms.config_path()), {"token": "secret"})

    def test_printer_choice(self):
        self.assertEqual(ms.printer_choice({}), ("none", ""))
        self.assertEqual(ms.printer_choice(ms.set_usb_printer({})), ("usb", ""))
        self.assertEqual(
            ms.printer_choice(ms.set_bluetooth_printer({}, address="66:32:d8:85:fb:52", name="P")),
            ("bluetooth", "66:32:D8:85:FB:52"),
        )
        self.assertEqual(
            ms.printer_choice(ms.set_network_printer({}, host="192.168.1.50", port=9100)),
            ("network", "192.168.1.50:9100"),
        )

    def test_parse_host_port(self):
        self.assertEqual(ms.parse_host_port("192.168.1.50"), ("192.168.1.50", 9100))
        self.assertEqual(ms.parse_host_port(" printer.local:9101 "), ("printer.local", 9101))
        for bad in ("", "1.2.3.4:abc", "1.2.3.4:70000", "http://x"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ms.parse_host_port(bad)

    def test_agent_ids(self):
        self.assertEqual(ms.default_agent_id("Codesaps-MacBook-Pro.local"), "codesaps-macbook-pro")
        self.assertEqual(ms.default_agent_id(""), ms.default_agent_id(""))  # never empty
        self.assertTrue(ms.default_agent_id("..."))
        self.assertEqual(ms.clean_agent_id("  Kitchen PC #2 "), "kitchen-pc-2")

    def test_default_server_is_the_live_https_api(self):
        # http://api.meelmate.in:8000 (the old example) is closed: Connect failed with it.
        self.assertEqual(ms.DEFAULT_API_BASE, "https://api.meelmate.in/api/v1")
        example = load_config(Path(__file__).resolve().parent.parent / "config.example.yaml")
        self.assertEqual(example.api_base, ms.DEFAULT_API_BASE)

    def test_has_token(self):
        self.assertFalse(ms.has_token({}))
        self.assertFalse(ms.has_token({"token": "REPLACE_WITH_PRINT_AGENT_TOKEN"}))
        self.assertTrue(ms.has_token({"token": "abc"}))


class FakeResponse:
    def __init__(self, status, payload=None, raise_json=False):
        self.status_code, self.payload, self.raise_json = status, payload, raise_json

    def json(self):
        if self.raise_json:
            raise ValueError("not json")
        return self.payload


class CheckConnectionTests(unittest.TestCase):
    def call(self, response=None, error=None):
        seen = {}

        def post(url, json=None, headers=None, timeout=None):
            seen.update(url=url, json=json, headers=headers)
            if error:
                raise error
            return response

        try:
            result = ms.check_connection("https://api.example.in/api/v1/", " tok ", "Counter Mac", post=post, version="0.6.0")
        finally:
            self.seen = seen
        return result

    def test_ok_returns_shop_and_sends_unknown_printer_heartbeat(self):
        shop = self.call(FakeResponse(200, {"ok": True, "data": {"shop": {"name": "Demo Cafe", "slug": "democafe"}}}))
        self.assertEqual(shop, {"name": "Demo Cafe", "slug": "democafe"})
        self.assertEqual(self.seen["url"], "https://api.example.in/api/v1/print-jobs/agent/heartbeat/")
        self.assertEqual(self.seen["headers"]["Authorization"], "PrintAgent tok")
        self.assertEqual(self.seen["json"]["printer_status"], "unknown")
        self.assertEqual(self.seen["json"]["agent_id"], "counter-mac")
        self.assertEqual(self.seen["json"]["meta"]["app"], "mac")

    def test_older_server_without_shop(self):
        self.assertEqual(self.call(FakeResponse(200, {"ok": True, "data": {}})), {"name": "", "slug": ""})

    def test_bad_token(self):
        with self.assertRaisesRegex(ms.ConnectError, "did not accept this token"):
            self.call(FakeResponse(401, {"ok": False}))

    def test_unreachable(self):
        with self.assertRaisesRegex(ms.ConnectError, "Can't reach api.example.in"):
            self.call(error=OSError("Connection refused"))

    def test_not_meelmate(self):
        with self.assertRaisesRegex(ms.ConnectError, "not MeelMate"):
            self.call(FakeResponse(404, raise_json=True))

    def test_error_envelope(self):
        with self.assertRaisesRegex(ms.ConnectError, "Tenant suspended"):
            self.call(FakeResponse(400, {"ok": False, "error": {"message": "Tenant suspended"}}))


def status(**kw):
    base = {
        "state": "running", "api_ok": True, "api_error": "", "shop": {"name": "Demo Cafe", "slug": "democafe"},
        "printer_status": "online", "printer_name": "BlueTooth Printer", "printer_error": "",
        "last_job": None,
    }
    base.update(kw)
    return base


class MenuViewTests(unittest.TestCase):
    def view(self, st, **kw):
        kw.setdefault("configured", True)
        kw.setdefault("agent_running", True)
        return ms.menu_view(st, **kw)

    def test_not_configured(self):
        v = self.view(None, configured=False)
        self.assertEqual(v["tone"], "error")
        self.assertIn("Connect to MeelMate", v["connection"])

    def test_agent_stopped_with_restart(self):
        v = self.view(None, agent_running=False, restart_in=4.2, agent_error="Set token in config.yaml")
        self.assertEqual(v["tone"], "error")
        self.assertEqual(v["connection"], "Print agent stopped — restarting in 4s")
        self.assertIn("Set token", v["printer"])

    def test_starting(self):
        self.assertEqual(self.view(None)["tone"], "idle")
        self.assertEqual(self.view({"state": "starting"})["connection"], "Starting…")

    def test_all_good(self):
        v = self.view(status())
        self.assertEqual(v["tone"], "online")
        self.assertEqual(v["connection"], "Connected · Demo Cafe")
        self.assertEqual(v["printer"], "Printer online · BlueTooth Printer")
        self.assertEqual(v["last"], "")

    def test_printer_offline_is_amber_with_reason(self):
        v = self.view(status(printer_status="offline", printer_error="BlueTooth Printer not reachable (0xe00002bc)"))
        self.assertEqual(v["tone"], "offline")
        self.assertTrue(v["printer"].startswith("Printer offline — BlueTooth Printer not reachable"))
        self.assertIn("0xe00002bc", v["printer_tip"])

    def test_not_connected_is_red_even_with_printer_up(self):
        v = self.view(status(api_ok=False, api_error="HTTP 401: Invalid print agent token"))
        self.assertEqual(v["tone"], "error")
        self.assertTrue(v["connection"].startswith("Not connected — HTTP 401"))

    def test_no_printer_chosen(self):
        v = self.view(status(printer_status="unknown", printer_error="No printer chosen. Pick one in the MeelMate Print menu."))
        self.assertEqual(v["tone"], "offline")
        self.assertEqual(v["printer"], "No printer chosen — use Printer ▸")

    def test_last_job(self):
        printed = self.view(status(last_job={"label": "KOT 3 · Kitchen", "status": "printed", "at": "2026-10-17T14:12:00+00:00"}))
        self.assertTrue(printed["last"].startswith("Last: KOT 3 · Kitchen printed "))
        failed = self.view(status(last_job={"label": "Bill A/1", "status": "failed", "at": None}))
        self.assertEqual(failed["last"], "Last: Bill A/1 failed")


class FakeProc:
    _next_pid = 100

    def __init__(self):
        FakeProc._next_pid += 1
        self.pid = FakeProc._next_pid
        self.code = None
        self.terminated = self.killed = False

    def poll(self):
        return self.code

    def terminate(self):
        self.terminated = True
        self.code = -15

    def kill(self):
        self.killed = True
        self.code = -9

    def wait(self, timeout=None):
        return self.code


class SupervisorTests(TempHome):
    def make(self):
        self.t = 0.0
        self.wall = 1_000_000.0
        self.procs: list[FakeProc] = []

        def popen(cmd, **kw):
            proc = FakeProc()
            self.procs.append(proc)
            return proc

        return ms.AgentSupervisor(
            lambda: ["agent", "--run"], log_file=ms.log_path(), status_file=ms.status_path(),
            popen=popen, clock=lambda: self.t, wall=lambda: self.wall,
        )

    def test_crash_restarts_with_backoff(self):
        sup = self.make()
        sup.start()
        ms.log_path().write_text("starting\nSet token in config.yaml\n")
        delays = []
        for _ in range(5):
            self.procs[-1].code = 1
            sup.poll()
            self.assertFalse(sup.running)
            self.assertEqual(sup.last_error, "Set token in config.yaml")
            delays.append(sup.restart_in())
            self.t += sup.restart_in()
            sup.poll()
            self.assertTrue(sup.running)
        self.assertEqual(delays, [2, 5, 10, 30, 30])

    def test_healthy_run_resets_backoff(self):
        sup = self.make()
        sup.start()
        self.procs[-1].code = 1
        sup.poll()
        self.t += 2
        sup.poll()
        self.t += 600  # ran 10 minutes, then died
        ms.status_path().write_text("{}")
        self.wall = ms.status_path().stat().st_mtime
        self.procs[-1].code = 1
        sup.poll()
        self.assertEqual(sup.restart_in(), 2)

    def test_stale_status_kills_hung_agent(self):
        sup = self.make()
        sup.start()
        ms.status_path().write_text("{}")
        self.wall = ms.status_path().stat().st_mtime + 30
        self.t += 120
        sup.poll()
        self.assertTrue(self.procs[0].code is None)  # status fresh → left alone
        self.wall += 100
        sup.poll()
        self.assertTrue(self.procs[0].killed)
        self.assertIn("stopped answering", sup.last_error)
        self.assertIsNotNone(sup.restart_in())

    def test_stop_terminates_and_disables_restart(self):
        sup = self.make()
        sup.start()
        sup.stop()
        self.assertTrue(self.procs[0].terminated)
        self.t += 100
        sup.poll()
        self.assertEqual(len(self.procs), 1)

    def test_restart_spawns_new_child(self):
        sup = self.make()
        sup.start()
        sup.restart()
        self.assertEqual(len(self.procs), 2)
        self.assertTrue(self.procs[0].terminated)
        self.assertTrue(sup.running)


class LoginItemTests(TempHome):
    def setUp(self):
        super().setUp()
        self.plist = self.home / "LaunchAgents" / "com.meelmate.print.plist"
        self.calls: list[list[str]] = []
        self._launchctl = mock.patch.object(ms, "_launchctl", lambda *a: self.calls.append(list(a)) or 0)
        self._run = mock.patch.object(subprocess, "run", lambda args, **kw: self.calls.append(list(args)))
        self._launchctl.start()
        self._run.start()

    def tearDown(self):
        self._run.stop()
        self._launchctl.stop()
        super().tearDown()

    def test_enable_writes_plist_without_loading_it(self):
        ms.set_login_item(True, EXE, self.plist)
        data = plistlib.loads(self.plist.read_bytes())
        self.assertEqual(data["Label"], "com.meelmate.print")
        self.assertEqual(data["ProgramArguments"], [EXE])
        self.assertEqual(data["KeepAlive"], {"SuccessfulExit": False})
        self.assertTrue(data["RunAtLoad"])
        self.assertTrue(ms.login_item_enabled(EXE, self.plist))
        self.assertEqual(self.calls, [])  # no bootstrap: would start a second copy

    def test_disable_removes_only_our_plist(self):
        ms.set_login_item(True, EXE, self.plist)
        ms.set_login_item(False, EXE, self.plist)
        self.assertFalse(self.plist.exists())

    def test_enable_replaces_legacy_applescript_agent(self):
        legacy = "/Applications/MeelMate Print.app/Contents/Resources/agent/meelmate-print"
        self.plist.parent.mkdir(parents=True)
        self.plist.write_bytes(plistlib.dumps({"Label": "com.meelmate.print", "ProgramArguments": [legacy, "--transport", "usb"]}))
        with mock.patch.dict(os.environ, {"XPC_SERVICE_NAME": "0"}):
            ms.set_login_item(True, EXE, self.plist)
        self.assertIn(["bootout", f"gui/{os.getuid()}/com.meelmate.print"], self.calls)
        self.assertIn(["pkill", "-f", legacy], self.calls)
        self.assertEqual(ms.login_item_program(self.plist), EXE)

    def test_never_boots_out_the_job_we_run_under(self):
        self.plist.parent.mkdir(parents=True)
        self.plist.write_bytes(plistlib.dumps({"Label": "com.meelmate.print", "ProgramArguments": ["/old/agent"]}))
        with mock.patch.dict(os.environ, {"XPC_SERVICE_NAME": "com.meelmate.print"}):
            self.assertFalse(ms.stop_legacy_agent(EXE, self.plist))
        self.assertEqual(self.calls, [])


class LogTests(TempHome):
    def test_last_log_line_and_rotate(self):
        log = ms.log_path()
        log.write_text("a\n\nlast line  \n\n")
        self.assertEqual(ms.last_log_line(log), "last line")
        self.assertEqual(ms.last_log_line(self.home / "missing.log"), "")
        ms.rotate_log(log, max_bytes=3)
        self.assertFalse(log.exists())
        self.assertTrue(log.with_name("print-agent.log.1").exists())


if __name__ == "__main__":
    unittest.main()


class MacAppImportTests(unittest.TestCase):
    """pyobjc checks every method of an NSObject subclass when the class is created;
    a helper without @objc.python_method only fails at app start. Import it here."""

    def test_mac_app_module_loads(self):
        import importlib.util

        if importlib.util.find_spec("AppKit") is None:
            self.skipTest("pyobjc AppKit not installed")
        import importlib

        mod = importlib.import_module("meelmate_print.mac_app")
        self.assertTrue(hasattr(mod.AppController, "testPage_"))
