"""Agent 1.2.6 paper low + printer check (print-agent.md § Paper low + printer check): slip mm,
DLE EOT answers, sensor reads that never break printing, paper_used_mm on the ack, heartbeat
``paper`` → tray words, New roll, capabilities from the check answers.

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from meelmate_print import printer_check as pc  # noqa: E402
from meelmate_print.agent import Agent, capabilities_path, check_request_path  # noqa: E402
from meelmate_print.app_api import menu_summary  # noqa: E402
from meelmate_print.app_support import ConnectError, new_roll  # noqa: E402
from meelmate_print.network_transport import NetworkTransport  # noqa: E402
from meelmate_print.render import (  # noqa: E402
    COLS_58,
    GS_CUT_FULL,
    LINE_DOTS,
    Doc,
    build_check_slip,
    doc_paper_mm,
    job_paper_mm,
    qr_dots,
    to_escpos,
)
from meelmate_print.win_usbprint_transport import ERROR_IO_PENDING, UsbPrintTransport  # noqa: E402
from test_agent import Clock, FakeApi, FakeTransport, cfg, fixture  # noqa: E402
from test_app_api import ApiCase  # noqa: E402
from test_windows import PATH, FakeKernel32, fake_win  # noqa: E402


def mm(dots: int) -> int:
    return int(round(dots * 25.4 / 203))


class SlipMmTests(unittest.TestCase):
    def test_lines_tall_lines_feeds_spacing_qr_cut(self):
        d = Doc(COLS_58)
        for _ in range(10):
            d.text("x")  # 10 x 30 dots
        self.assertEqual(doc_paper_mm(d), mm(300))  # 37.5 mm -> 38
        d.banner("TOTAL")  # tall: 60 dots
        d.blank(2)  # 60
        self.assertEqual(doc_paper_mm(d), mm(420))
        d.spacing(20)
        d.text("tight")  # 20
        d.spacing(None)
        d.qr("upi://pay?pa=shop@okaxis&am=231.00", 5)  # 34 bytes -> version 3 = 29 modules
        self.assertEqual(qr_dots("upi://pay?pa=shop@okaxis&am=231.00", 5), 29 * 5)
        d.cut(3)  # 3 feed lines
        total = 420 + 20 + 145 + LINE_DOTS + 3 * LINE_DOTS
        self.assertEqual(doc_paper_mm(d), mm(total))
        self.assertEqual(doc_paper_mm(d, feed_before_cut=2), mm(total + 2 * LINE_DOTS))

    def test_real_jobs(self):
        bill = job_paper_mm(fixture("bill_gst.json"))
        kot = job_paper_mm(fixture("kot_new.json"))
        self.assertGreater(bill, kot)
        self.assertGreater(kot, 20)
        self.assertLess(bill, 400)
        self.assertEqual(job_paper_mm(fixture("drawer_cash.json")), 0)  # no paper
        self.assertEqual(job_paper_mm({"kind": "bill", "payload": "broken"}), 0)  # never raises

    def test_check_slip_has_both_rulers_and_cuts(self):
        data = to_escpos(build_check_slip("Counter"), cut="full")
        self.assertIn(b"[58" + b"=" * 26 + b"58]", data)
        self.assertIn(b"[80" + b"=" * 42 + b"80]", data)
        self.assertTrue(data.endswith(GS_CUT_FULL))


class DleEotTests(unittest.TestCase):
    def test_paper_roll_byte(self):
        self.assertEqual(pc.paper_sensor_state(0x12), "ok")
        self.assertEqual(pc.paper_sensor_state(b"\x1e"), "near_end")  # 0x0C bits
        self.assertEqual(pc.paper_sensor_state(b"\x72"), "out")  # 0x60 bits
        self.assertEqual(pc.paper_sensor_state(b"\x7e"), "out")  # out wins
        self.assertEqual(pc.paper_sensor_state(None), "no_answer")
        self.assertEqual(pc.paper_sensor_state(b""), "no_answer")
        self.assertEqual(pc.paper_sensor_state(b"\x00"), "no_answer")  # not a status byte
        self.assertEqual(pc.paper_sensor_state(b"\xff"), "no_answer")
        self.assertEqual(pc.cover_open(0x16), True)
        self.assertEqual(pc.cover_open(0x12), False)
        self.assertIsNone(pc.cover_open(None))
        self.assertEqual(pc.DLE_EOT_PAPER, b"\x10\x04\x04")


class ReadKernel(FakeKernel32):
    """FakeKernel32 + ReadFile: ``answer`` bytes, or never completes (hang)."""

    def __init__(self, answer=None, **kw):
        super().__init__(**kw)
        self.answer = answer
        self.reads = 0
        self.writes: list[bytes] = []

    def WriteFile(self, handle, buf, size, written, ov):
        self.writes.append(bytes(buf.raw[:size]))
        return super().WriteFile(handle, buf, size, written, ov)

    def ReadFile(self, handle, buf, size, got, ov):
        self.calls.append("ReadFile")
        self.reads += 1
        if self.answer is None or self.reads == 1:  # first read = drain: nothing waiting
            self.last_error = ERROR_IO_PENDING
            self.read_pending = True
            return 0
        buf[0] = self.answer
        self.pending_bytes = 1
        return 1

    def WaitForSingleObject(self, event, ms):
        if getattr(self, "read_pending", False) and not self.cancelled:
            self.waits.append(ms)
            time.sleep(ms / 1000)
            return 0x102
        return super().WaitForSingleObject(event, ms)

    def CancelIoEx(self, handle, ov):
        self.calls.append("CancelIoEx")
        self.read_pending = False
        self.cancelled_read = True
        return 1

    def GetOverlappedResult(self, handle, ov, done, wait):
        if getattr(self, "cancelled_read", False):
            self.cancelled_read = False
            self.last_error = 995
            return 0
        return super().GetOverlappedResult(handle, ov, done, wait)


class UsbQueryTests(unittest.TestCase):
    def transport(self, kernel):
        win = fake_win(kernel)
        win.device_paths = lambda: [PATH]
        return UsbPrintTransport(0x0456, 0x0808, win=win)

    def test_answer(self):
        kernel = ReadKernel(answer=b"\x1e")
        self.assertEqual(self.transport(kernel).query_status(pc.DLE_EOT_PAPER, 0.05), b"\x1e")
        self.assertIn(b"\x10\x04\x04", kernel.writes)

    def test_no_answer_within_the_limit(self):
        kernel = ReadKernel(answer=None)
        began = time.monotonic()
        self.assertIsNone(self.transport(kernel).query_status(pc.DLE_EOT_PAPER, 0.05))
        self.assertLess(time.monotonic() - began, 1.0)
        self.assertIn("CancelIoEx", kernel.calls)

    def test_unplugged(self):
        win = fake_win(ReadKernel())
        win.device_paths = lambda: []
        self.assertIsNone(UsbPrintTransport(1, 2, win=win).query_status(pc.DLE_EOT_PAPER))


class NetworkQueryTests(unittest.TestCase):
    def serve(self, reply: bytes | None):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        got: list[bytes] = []

        def run():
            conn, _ = srv.accept()
            with conn:
                got.append(conn.recv(16))
                if reply:
                    conn.sendall(reply)
                else:
                    time.sleep(0.5)
            srv.close()

        threading.Thread(target=run, daemon=True).start()
        return srv.getsockname()[1], got

    def test_answer_and_silence(self):
        port, got = self.serve(b"\x12")
        t = NetworkTransport("127.0.0.1", port)
        self.assertEqual(t.query_status(pc.DLE_EOT_PAPER, 1.0), b"\x12")
        self.assertEqual(got, [b"\x10\x04\x04"])
        port, _ = self.serve(None)
        began = time.monotonic()
        self.assertIsNone(NetworkTransport("127.0.0.1", port).query_status(pc.DLE_EOT_PAPER, 0.1))
        self.assertLess(time.monotonic() - began, 1.0)
        self.assertIsNone(NetworkTransport("127.0.0.1", 1).query_status(pc.DLE_EOT_PAPER, 0.1))


class SensorTransport(FakeTransport):
    mode = "usb"

    def __init__(self, answer=None, error=None, **kw):
        super().__init__(probe=(True, "USB 4b43:3830"), **kw)
        self.answer = answer
        self.error = error
        self.queries: list[bytes] = []

    def query_status(self, command, timeout=1.0):
        self.queries.append(command)
        if self.error:
            raise self.error
        return self.answer


class PaperApi(FakeApi):
    def __init__(self, paper=None, **kw):
        super().__init__(**kw)
        self.paper = paper

    def heartbeat(self, **kw):
        data = super().heartbeat(**kw)
        if self.paper is not False:
            data["paper"] = self.paper
        return data


BILL = {"id": "b1", "kind": "bill", "payload": json.loads(json.dumps(fixture("bill_gst.json")["payload"]))}


class AgentPaperTests(unittest.TestCase):
    def make(self, transport, api=None, status_file=None):
        api = api or PaperApi()
        agent = Agent(cfg(transport="usb"), transport, api=api, clock=Clock(), sleep=lambda s: None,
                      log=lambda m: None, status_file=status_file)
        return agent, api

    def test_printed_ack_carries_paper_used_mm(self):
        agent, api = self.make(SensorTransport(answer=b"\x12"))
        agent.start()
        api.jobs = [dict(BILL)]
        agent.tick()
        self.assertEqual(api.acks[-1][1], "printed")
        self.assertEqual(api.ack_extra[-1], {"paper_used_mm": job_paper_mm(BILL), "route": "main"})
        self.assertGreater(api.ack_extra[-1]["paper_used_mm"], 100)
        api.jobs = [{"id": "d1", "kind": "drawer_kick", "payload": {}}]
        agent.tick()
        self.assertEqual(api.ack_extra[-1], {"route": "main"})  # no paper, no paper field

    def test_sensor_failure_never_breaks_printing(self):
        for transport in (SensorTransport(error=OSError("usb gone")), FakeTransport(), SensorTransport()):
            agent, api = self.make(transport)
            agent.start()
            api.jobs = [dict(BILL)]
            agent.tick()
            self.assertEqual(api.acks[-1][1], "printed")
            self.assertEqual(agent.paper_sensor, "no_answer")
            self.assertEqual(agent.printer_status, "online")
            self.assertEqual(api.heartbeats[-1]["meta"]["paper_sensor"], "no_answer")

    def test_sensor_after_jobs_only_when_it_answers(self):
        quiet = SensorTransport(answer=None)
        agent, api = self.make(quiet)
        agent.start()
        asked = len(quiet.queries)
        api.jobs = [dict(BILL)]
        agent.tick()
        self.assertEqual(len(quiet.queries), asked)  # a one-way printer costs nothing per job
        talks = SensorTransport(answer=b"\x12")
        agent, api = self.make(talks)
        agent.start()
        asked = len(talks.queries)
        talks.answer = b"\x1e"
        api.jobs = [dict(BILL)]
        agent.tick()
        self.assertEqual(len(talks.queries), asked + 1)
        self.assertEqual(agent.paper_sensor, "near_end")
        self.assertTrue(agent.saw_near_end)

    def test_near_end_is_a_warning_and_wins_over_lpt(self):
        t = SensorTransport(answer=b"\x1e")
        t.warning = "Paper out?"  # LPT says paper out, the roll sensor says near end
        agent, api = self.make(t)
        agent.start()
        hb = api.heartbeats[-1]
        self.assertEqual(hb["printer_status"], "online")
        self.assertEqual(hb["meta"]["paper_sensor"], "near_end")
        self.assertEqual(hb["meta"]["printer_warning"], "Paper low")
        t.answer = None  # no DLE EOT answer: the LPT warning is all we have
        agent.check_printer()
        self.assertEqual(agent.printer_warning, "Paper out?")

    def test_heartbeat_paper_goes_to_status(self):
        paper = {"enabled": True, "low": True, "source": "counter", "bills_left": 4, "sensor": "no_answer"}
        agent, _ = self.make(FakeTransport(), PaperApi(paper=paper))
        agent.start()
        self.assertEqual(agent.status()["paper"], paper)
        agent.api.paper = None  # warning switched off
        agent.heartbeat()
        self.assertIsNone(agent.status()["paper"])
        agent.api.paper = False  # older server: key missing → unchanged
        agent.heartbeat()
        self.assertIsNone(agent.status()["paper"])


class CheckStepTests(unittest.TestCase):
    def setUp(self):
        import tempfile

        self._tmp = tempfile.TemporaryDirectory()
        self.status_file = Path(self._tmp.name) / "counter.json"

    def tearDown(self):
        self._tmp.cleanup()

    def ask(self, agent, step, nonce="n1"):
        check_request_path(self.status_file).write_text(json.dumps({"step": step, "nonce": nonce}))
        agent.tick()
        return json.loads(self.status_file.read_text())["check"]

    def test_sensors_slip_drawer_and_capabilities_in_heartbeat(self):
        answers = {pc.DLE_EOT[1]: b"\x12", pc.DLE_EOT[2]: b"\x12", pc.DLE_EOT[4]: b"\x1e"}
        t = SensorTransport()
        t.query_status = lambda cmd, timeout=1.0: answers.get(cmd)
        api = PaperApi()
        agent = Agent(cfg(transport="usb"), t, api=api, clock=Clock(), sleep=lambda s: None,
                      log=lambda m: None, status_file=self.status_file)
        agent.start()
        res = self.ask(agent, "sensors")
        self.assertEqual((res["ok"], res["nonce"], res["sensors"]), (True, "n1", {"1": 0x12, "2": 0x12, "4": 0x1e}))
        res = self.ask(agent, "slip", "n2")
        self.assertTrue(res["ok"])
        self.assertIn(b"80 mm ruler", t.written[-1])
        self.assertTrue(t.written[-1].endswith(GS_CUT_FULL))
        res = self.ask(agent, "drawer", "n3")
        self.assertTrue(res["ok"])
        self.assertEqual(t.written[-1][:3], b"\x1b\x70\x00")
        res = self.ask(agent, "nonsense", "n4")
        self.assertFalse(res["ok"])
        caps = pc.assemble_capabilities({"4": 0x12}, {}, [])
        capabilities_path(self.status_file).write_text(json.dumps(caps))
        agent.heartbeat()
        sent = api.heartbeats[-1]["meta"]["capabilities"]
        self.assertEqual(sent["paper_sensor"], "near_end")  # seen near end since: upgraded
        self.assertEqual(caps["paper_sensor"], "out_only")


class CapabilitiesTests(unittest.TestCase):
    def test_from_answers(self):
        caps = pc.assemble_capabilities(
            {"1": 0x12, "2": 0x16, "4": 0x12},
            {"cut": "no_cutter", "paper_mm": "80", "drawer": "yes"},
            [{"transport": "usb", "label": "USB", "address": "4b43:3830"},
             {"transport": "usb", "label": "USB", "address": "4b43:3830"},
             {"transport": "network", "label": "WiFi", "address": "192.168.1.50:9100"}],
            checked_at="2026-11-10T10:00:00+00:00",
        )
        self.assertEqual(caps, {
            "checked_at": "2026-11-10T10:00:00+00:00", "answers_status": True, "paper_sensor": "out_only",
            "cover_sensor": True, "cutter": "no", "drawer": "yes", "buzzer": "unknown", "paper_mm": 80,
            "connections": [{"transport": "usb", "label": "USB", "address": "4b43:3830"},
                            {"transport": "network", "label": "WiFi", "address": "192.168.1.50:9100"}],
        })

    def test_skipped_and_silent(self):
        skipped = pc.assemble_capabilities(None, None, None)
        self.assertEqual((skipped["paper_sensor"], skipped["cutter"], skipped["drawer"], skipped["paper_mm"]),
                         ("unknown", "unknown", "unknown", None))
        self.assertIsNone(skipped["cover_sensor"])
        silent = pc.assemble_capabilities({"1": None, "2": None, "4": None}, {}, [])
        self.assertEqual((silent["answers_status"], silent["paper_sensor"]), (False, "none"))
        ticked = pc.assemble_capabilities({"4": None}, {"has_paper_low_sensor": True}, [])
        self.assertEqual(ticked["paper_sensor"], "near_end")
        near = pc.assemble_capabilities({"4": 0x1e}, {}, [])
        self.assertEqual(near["paper_sensor"], "near_end")


class PaperWordsTests(unittest.TestCase):
    def test_paper_text(self):
        self.assertEqual(pc.paper_text(None), ("", ""))
        self.assertEqual(pc.paper_text({"enabled": False, "low": True}), ("", ""))
        self.assertEqual(pc.paper_text({"enabled": True, "low": False, "sensor": "ok"}), ("", ""))
        self.assertEqual(pc.paper_text({"enabled": True, "low": True, "source": "counter", "bills_left": 4}),
                         ("low", "Paper low · about 4 bills left"))
        self.assertEqual(pc.paper_text({"enabled": True, "low": True, "source": "counter", "bills_left": 1}),
                         ("low", "Paper low · about 1 bill left"))
        self.assertEqual(pc.paper_text({"enabled": True, "low": True, "source": "sensor", "sensor": "near_end"}),
                         ("low", "Paper low · change the roll soon"))
        self.assertEqual(pc.paper_text({"enabled": True, "low": True, "source": "sensor", "sensor": "out"}),
                         ("out", "Paper out"))


class TrayTests(ApiCase):
    def test_paper_low_turns_the_tray_amber_with_words(self):
        paper = {"enabled": True, "low": True, "source": "counter", "bills_left": 4, "sensor": "no_answer"}
        self.status("counter", paper=paper)
        self.status("kitchen")
        state = self.ok("state")
        counter = next(p for p in state["printers"] if p["id"] == "counter")
        self.assertEqual(counter["paper_alert"], {"level": "low", "text": "Paper low · about 4 bills left"})
        summary = menu_summary(state)
        self.assertEqual(summary["tone"], "offline")  # amber
        row = next(p for p in summary["printers"] if p["id"] == "counter")
        self.assertEqual((row["tone"], row["paper"]), ("offline", "Paper low · about 4 bills left"))
        self.assertEqual(summary["paper_warning"], "Counter printer: Paper low · about 4 bills left")
        self.status("counter", paper=None)
        summary = menu_summary(self.ok("state"))
        self.assertEqual((summary["tone"], summary["paper_warning"]), ("online", ""))

    def test_new_roll_posts_with_the_printer_agent_id(self):
        calls = []
        self.api.roll = lambda base, token, agent_id: calls.append((base, token, agent_id)) or {"paper": {"low": False}}
        data = self.ok("new_roll", id="kitchen")
        self.assertEqual(calls, [("https://api.meelmate.in/api/v1", "tok-123", "counter-mac-kitchen")])
        self.assertEqual(data["paper"], {"low": False})

    def test_check_step_queues_for_the_running_agent(self):
        data = self.ok("check_step", id="counter", step="sensors")
        request = json.loads(check_request_path(self.fleet.status_file("counter")).read_text())
        self.assertEqual(request, {"step": "sensors", "nonce": data["nonce"]})
        self.assertEqual(self.ok("check_status", id="counter", nonce=data["nonce"]), {"pending": True})
        self.status("counter", check={"nonce": data["nonce"], "step": "sensors", "ok": True, "sensors": {"4": 18}})
        self.assertFalse(self.ok("check_status", id="counter", nonce=data["nonce"])["pending"])
        self.assertIn("Resume", self.fail("check_step", id="bar", step="slip"))
        self.assertIn("Unknown", self.fail("check_step", id="counter", step="x"))

    def test_save_check_writes_capabilities_and_fixes_settings(self):
        self.status("counter")
        data = self.ok("save_check", id="counter", sensors={"1": 18, "2": 18, "4": 18},
                       answers={"cut": "no_cutter", "paper_mm": 80},
                       connections=[{"transport": "network", "label": "WiFi", "address": "192.168.1.50:9100"}])
        caps = json.loads(capabilities_path(self.fleet.status_file("counter")).read_text())
        self.assertEqual(caps, data["capabilities"])
        self.assertEqual([c["transport"] for c in caps["connections"]], ["usb", "network"])
        self.assertEqual(data["changed"], ["cut", "paper"])
        entry = next(e for e in self.raw()["printers"] if e["id"] == "counter")
        self.assertEqual((entry["paper"], entry["cut"]), (80, "none"))
        state = self.ok("state")
        self.assertEqual(next(p for p in state["printers"] if p["id"] == "counter")["capabilities"]["cutter"], "no")


class NewRollCallTests(unittest.TestCase):
    def test_post_and_errors(self):
        sent = []

        def post(url, **kw):
            sent.append((url, kw))
            return SimpleNamespace(status_code=200, json=lambda: {"ok": True, "data": {"id": "a1", "paper": None}})

        self.assertEqual(new_roll("https://x.test/api/v1/", "tok", "pos-1", post=post)["id"], "a1")
        url, kw = sent[0]
        self.assertEqual(url, "https://x.test/api/v1/print-jobs/agent/new-roll/")
        self.assertEqual(kw["json"], {"agent_id": "pos-1"})
        self.assertEqual(kw["headers"]["Authorization"], "PrintAgent tok")

        def denied(url, **kw):
            return SimpleNamespace(status_code=404, json=lambda: {"ok": False, "error": {"message": "Unknown agent"}})

        with self.assertRaises(ConnectError):
            new_roll("https://x.test/api/v1", "tok", "pos-1", post=denied)

        def down(url, **kw):
            raise OSError("no route")

        with self.assertRaises(ConnectError):
            new_roll("https://x.test/api/v1", "tok", "pos-1", post=down)


if __name__ == "__main__":
    unittest.main()
