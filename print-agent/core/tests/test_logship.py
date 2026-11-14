"""Agent 1.2.6 (print-agent.md § Freeze-proof USB + log upload): a supervisor that can't get
stuck, restart markers, log text for upload (tail, size cap, no secrets), send_log / marker
uploads that never break printing, per-printer log rotation, printer_warning in meta.

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from meelmate_print import logship  # noqa: E402
from meelmate_print.agent import LOG_RETRY_SECONDS, MARKER_TRIES, Agent  # noqa: E402
from meelmate_print.api import PrintApiError  # noqa: E402
from meelmate_print.config import AGENT_VERSION  # noqa: E402
from meelmate_print.app_support import KILL_WAIT_SECONDS, STALE_STATUS_SECONDS, AgentSupervisor, Fleet  # noqa: E402
from test_agent import Clock, FakeApi, FakeTransport, cfg  # noqa: E402

TOKEN = "pa_live_SECRET123456"


class TempDir(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.logs = self.dir / "logs"
        self.logs.mkdir()

    def tearDown(self):
        self._tmp.cleanup()


# --- supervisor -----------------------------------------------------------------------------


class StuckProc:
    """A child stuck in a kernel USB write: kill() does nothing, wait() always times out."""

    _next = 900

    def __init__(self, stuck=False, wait_error=None):
        StuckProc._next += 1
        self.pid = StuckProc._next
        self.stuck = stuck
        self.wait_error = wait_error
        self.code = None
        self.killed = self.terminated = 0
        self.waits: list = []
        self.env: dict = {}

    def poll(self):
        return self.code

    def terminate(self):
        self.terminated += 1
        if not self.stuck:
            self.code = -15

    def kill(self):
        self.killed += 1
        if not self.stuck:
            self.code = -9

    def wait(self, timeout=None):
        self.waits.append(timeout)
        if self.wait_error:
            raise self.wait_error
        if self.code is None:
            raise subprocess.TimeoutExpired("agent", timeout)
        return self.code


class SupervisorTests(TempDir):
    def make(self, stuck=True, wait_error=None):
        self.t = 0.0
        self.wall = 1_000_000.0
        self.procs: list[StuckProc] = []
        self.lines: list[str] = []
        first = {"stuck": stuck, "wait_error": wait_error}

        def popen(cmd, **kw):
            proc = StuckProc(**first) if not self.procs else StuckProc()
            proc.env = kw.get("env") or {}
            self.procs.append(proc)
            return proc

        self.log_file = self.logs / "printer-counter.log"
        self.status_file = self.dir / "status" / "counter.json"
        return AgentSupervisor(
            lambda: ["agent", "--run"], log_file=self.log_file, status_file=self.status_file,
            popen=popen, clock=lambda: self.t, wall=lambda: self.wall, log=self.lines.append,
        )

    def freeze(self, sup):
        """Status never written, 2 minutes pass: the supervisor kills the child."""
        self.t += STALE_STATUS_SECONDS + 30
        sup.poll()

    def test_kill_that_times_out_still_starts_a_new_child(self):
        sup = self.make(stuck=True)
        sup.start()
        self.freeze(sup)  # must not raise TimeoutExpired (1.2.5 did, and never restarted)
        stuck = self.procs[0]
        self.assertEqual(stuck.killed, 1)
        self.assertEqual(stuck.waits, [KILL_WAIT_SECONDS])
        self.assertIsNone(sup.proc)
        self.assertEqual(sup.zombies, [stuck])
        self.assertIn("stopped answering", sup.last_error)
        self.assertTrue(any("did not exit" in line for line in self.lines))
        self.t += sup.restart_in()
        sup.poll()
        self.assertEqual(len(self.procs), 2)
        self.assertTrue(sup.running)
        # The marker for the next child: reason + time.
        marker = json.loads((self.logs / "restarted-counter.json").read_text())
        self.assertEqual(marker["reason"], "restarted_after_freeze")
        self.assertTrue(marker["at"].startswith("1970-01-12T"))
        # The stuck one finally goes: reaped, not waited on.
        stuck.code = -9
        sup.poll()
        self.assertEqual(sup.zombies, [])

    def test_wait_error_of_any_kind_does_not_escape(self):
        sup = self.make(stuck=True, wait_error=OSError("access denied"))
        sup.start()
        self.freeze(sup)
        self.assertIsNotNone(sup.restart_in())

    def test_stop_never_raises_on_a_stuck_child(self):
        sup = self.make(stuck=True)
        sup.start()
        sup.stop(timeout=0.01)
        stuck = self.procs[0]
        self.assertEqual((stuck.terminated, stuck.killed), (1, 1))
        self.assertEqual(sup.zombies, [stuck])
        self.assertFalse(sup.enabled)
        sup.start()  # Resume / restart still works
        self.assertEqual(len(self.procs), 2)
        self.assertFalse((self.logs / "restarted-counter.json").exists())  # a stop is no freeze

    def test_crash_writes_one_marker(self):
        sup = self.make(stuck=False)
        sup.start()
        self.procs[0].code = 1
        sup.poll()
        marker = logship.read_marker(self.logs / "restarted-counter.json")
        self.assertEqual(marker["reason"], "crash")
        self.assertIn("exit code 1", marker["detail"])
        logship.remove_marker(self.logs / "restarted-counter.json")
        self.t += sup.restart_in()
        sup.poll()
        self.procs[-1].code = 1  # crashes again within 10 min: no second upload
        sup.poll()
        self.assertFalse((self.logs / "restarted-counter.json").exists())

    def test_clean_exit_writes_no_marker(self):
        sup = self.make(stuck=False)
        sup.start()
        self.procs[0].code = 0
        sup.poll()
        self.assertFalse((self.logs / "restarted-counter.json").exists())

    def test_child_gets_its_log_file_and_log_rotates(self):
        sup = self.make()
        self.log_file.write_bytes(b"x" * 100)
        small = lambda p: logship.rotate_log(p, max_bytes=50)  # noqa: E731
        with mock.patch("meelmate_print.app_support.rotate_log", small):
            sup.start()
        self.assertEqual(self.procs[0].env[logship.LOG_FILE_ENV], str(self.log_file))
        self.assertEqual((self.logs / "printer-counter.log.1").read_bytes(), b"x" * 100)
        self.assertEqual(self.log_file.read_bytes(), b"")

    def test_fleet_marker_path(self):
        fleet = Fleet(lambda pid: ["agent"], status_dir=self.dir / "status", log_dir=self.logs)
        self.assertEqual(fleet.marker_file("bar"), self.logs / "restarted-bar.json")
        self.assertEqual(logship.marker_path(fleet.log_file("bar")), fleet.marker_file("bar"))


# --- log text --------------------------------------------------------------------------------


class LogTextTests(TempDir):
    def test_sections_newest_lines_and_cap(self):
        printer = self.logs / "printer-counter.log"
        (self.logs / "printer-counter.log.1").write_text("".join(f"old {i}\n" for i in range(5000)))
        printer.write_text("".join(f"new {i}\n" for i in range(5000)))
        app = self.logs / "print-agent.log"
        app.write_text("".join(f"app {i}\n" for i in range(50000)))
        text = logship.build_log_text(printer, app, header="HEAD", limit=40_000)
        self.assertLessEqual(len(text.encode("utf-8")), 40_000)
        self.assertTrue(text.startswith("HEAD\n===== printer log: printer-counter.log.1 + printer-counter.log =====\n"))
        self.assertIn("\nnew 4999\n", text)  # newest printer line kept
        self.assertTrue(text.rstrip().endswith("app 49999"))  # newest app line kept
        self.assertIn("===== app log: print-agent.log =====", text)
        self.assertNotIn("app 0\n", text)  # oldest dropped
        # Every kept line is whole.
        body = text.split("=====\n", 1)[1]
        first = body.splitlines()[0]
        self.assertRegex(first, r"^(old|new) \d+$")

    def test_windows_line_endings_become_plain(self):
        printer = self.logs / "printer-counter.log"
        printer.write_bytes(b"one\r\ntwo\r\n")
        text = logship.build_log_text(printer, self.logs / "print-agent.log")
        self.assertIn("printer-counter.log =====\none\ntwo\n", text)
        self.assertNotIn("\r", text)

    def test_short_logs_kept_whole_and_old_file_first(self):
        printer = self.logs / "printer-counter.log"
        (self.logs / "printer-counter.log.1").write_text("a\nb\n")
        printer.write_text("c\n")
        text = logship.build_log_text(printer, self.logs / "print-agent.log")
        self.assertIn("printer-counter.log =====\na\nb\nc\n", text)
        self.assertIn("===== app log: print-agent.log =====\n(no log yet)", text)

    def test_secrets_stripped(self):
        printer = self.logs / "printer-counter.log"
        printer.write_text(
            f"config token {TOKEN}\n"
            "Authorization: PrintAgent abc.def-123\n"
            "token: hunter22\n"
            '{"token": "zz-top-secret", "agent_id": "pos"}\n'
            "printer online (USB 4b43:3830)\n"
        )
        text = logship.build_log_text(printer, None, secrets=[TOKEN])
        for secret in (TOKEN, "abc.def-123", "hunter22", "zz-top-secret"):
            self.assertNotIn(secret, text)
        self.assertIn("token: ***", text)
        self.assertIn('"agent_id": "pos"', text)
        self.assertIn("printer online (USB 4b43:3830)", text)


# --- agent: send_log / marker uploads ----------------------------------------------------------


class LogApi(FakeApi):
    def __init__(self, send_log=False, upload_error=None, **kw):
        super().__init__(**kw)
        self.send_log = send_log
        self.upload_error = upload_error
        self.uploads: list[dict] = []

    def heartbeat(self, **kw):
        data = super().heartbeat(**kw)
        data["send_log"] = self.send_log
        return data

    def upload_log(self, **kw):
        self.uploads.append(kw)
        if self.upload_error:
            raise PrintApiError(self.upload_error)
        self.send_log = False  # the server clears the ask
        return {"id": "log-1"}


class AgentUploadTests(TempDir):
    def make(self, api, transport=None):
        self.log_file = self.logs / "printer-counter.log"
        self.log_file.write_text(f"job 1 Bill\n  FAIL: Timed out\nusing token {TOKEN}\n")
        (self.logs / "print-agent.log").write_text("MeelMate Print 1.2.6 starting\n")
        self.lines: list[str] = []
        clock = Clock()
        agent = Agent(
            cfg(token=TOKEN, printer_id="counter"), transport or FakeTransport(), api=api,
            app="win", clock=clock, sleep=lambda s: None, log=self.lines.append,
            log_file=self.log_file, spawn=lambda fn: fn(),
        )
        return agent, clock

    def test_send_log_uploads_once(self):
        api = LogApi(send_log=True)
        agent, clock = self.make(api)
        agent.start()
        self.assertEqual(len(api.uploads), 1)
        up = api.uploads[0]
        self.assertEqual((up["agent_id"], up["reason"], up["agent_version"]), ("mac-counter", "requested", AGENT_VERSION))
        self.assertIn("FAIL: Timed out", up["text"])
        self.assertIn("MeelMate Print 1.2.6 starting", up["text"])
        self.assertNotIn(TOKEN, up["text"])
        for _ in range(5):
            clock.t += 11
            agent.tick()
        self.assertEqual(len(api.uploads), 1)

    def test_server_still_asking_right_after_upload_is_ignored(self):
        api = LogApi(send_log=True)
        agent, clock = self.make(api)
        agent.start()
        api.send_log = True  # server not caught up yet
        clock.t += 11
        agent.tick()
        self.assertEqual(len(api.uploads), 1)

    def test_marker_uploads_with_its_reason_then_is_deleted(self):
        marker = self.logs / "restarted-counter.json"
        logship.write_marker(marker, "restarted_after_freeze", detail="no status for 120 s")
        api = LogApi()
        agent, _ = self.make(api)
        agent.start()
        self.assertEqual([u["reason"] for u in api.uploads], ["restarted_after_freeze"])
        self.assertFalse(marker.exists())

    def test_upload_failure_never_breaks_printing_and_retries_slowly(self):
        marker = self.logs / "restarted-counter.json"
        logship.write_marker(marker, "crash")
        api = LogApi(upload_error="HTTP 500: boom", jobs=[{"id": "j1", "kind": "drawer_kick", "payload": {}}])
        agent, clock = self.make(api)
        agent.start()  # no exception
        self.assertEqual(len(api.uploads), 1)
        agent.tick()  # prints the job anyway
        self.assertIn(("j1", "printed", ""), api.acks)
        clock.t += LOG_RETRY_SECONDS / 2
        agent.tick()
        self.assertEqual(len(api.uploads), 1)  # not before 60 s
        for _ in range(MARKER_TRIES):
            clock.t += LOG_RETRY_SECONDS
            agent.tick()
        self.assertEqual(len(api.uploads), MARKER_TRIES)  # then given up
        self.assertFalse(marker.exists())
        self.assertTrue(any("given up" in line for line in self.lines))

    def test_upload_exception_of_any_kind_is_caught(self):
        class Boom(LogApi):
            def upload_log(self, **kw):
                raise ValueError("bad")

        api = Boom(send_log=True)
        agent, _ = self.make(api)
        agent.start()
        agent.tick()
        self.assertFalse(agent._upload_busy)

    def test_no_log_file_no_upload(self):
        api = LogApi(send_log=True)
        agent = Agent(cfg(), FakeTransport(), api=api, clock=Clock(), sleep=lambda s: None, log=lambda m: None,
                      spawn=lambda fn: fn())
        agent.start()
        self.assertEqual(api.uploads, [])

    def test_printer_warning_in_meta_while_online(self):
        transport = FakeTransport(probe=(True, "USB 4b43:3830"))
        transport.warning = "Paper out?"
        api = LogApi()
        agent, _ = self.make(api, transport)
        agent.start()
        hb = api.heartbeats[-1]
        self.assertEqual(hb["printer_status"], "online")
        self.assertEqual(hb["meta"]["printer_warning"], "Paper out?")
        self.assertEqual(hb["meta"]["printer_error"], "")
        self.assertEqual(agent.status()["printer_warning"], "Paper out?")
        transport.warning = ""
        agent.check_printer()
        self.assertEqual(agent.printer_warning, "")


if __name__ == "__main__":
    unittest.main()
