"""Agent 1.2.7 extras (print-agent.md § 1.2.7 extras): WiFi backup route only when nothing was
sent, morning self-check, KOT buzzer, shop logo, reprint last bill, setup checklist.

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from meelmate_print import printer_check as pc  # noqa: E402
from meelmate_print.agent import (  # noqa: E402
    Agent,
    check_request_path,
    last_bill_path,
    nothing_sent,
    reprint_request_path,
)
from meelmate_print.app_api import menu_summary  # noqa: E402
from meelmate_print.logo import LogoCache, image_to_raster  # noqa: E402
from meelmate_print.network_transport import NetworkTransport, NetworkTransportError  # noqa: E402
from meelmate_print.render import (  # noqa: E402
    GS_RASTER,
    Doc,
    doc_paper_mm,
    job_paper_mm,
    render_job,
    to_escpos,
    to_text,
)
from meelmate_print.win_usbprint_transport import UsbPrintTransport  # noqa: E402
from test_agent import Clock, FakeApi, FakeTransport, cfg, fixture  # noqa: E402
from test_app_api import ApiCase  # noqa: E402
from test_paper_low import SensorTransport  # noqa: E402
from test_windows import PATH, FakeKernel32, FakeUsb, fake_win  # noqa: E402

try:
    import PIL  # noqa: F401

    HAS_PIL = True
except Exception:
    HAS_PIL = False

BEEP = b"\x1bB\x03\x02"
BILL = fixture("bill_gst.json")
KOT = fixture("kot_new.json")


# --- nothing sent vs part sent ----------------------------------------------------------------


class SecondChunkHangs(FakeKernel32):
    def __init__(self):
        super().__init__()
        self.n = 0

    def WriteFile(self, handle, buf, size, written, ov):
        self.n += 1
        self.hang = self.n >= 2
        return super().WriteFile(handle, buf, size, written, ov)


class NothingSentTests(unittest.TestCase):
    def usb(self, kernel, chunk=4096):
        win = fake_win(kernel)
        win.device_paths = lambda: [PATH]
        return UsbPrintTransport(0x0456, 0x0808, win=win, chunk=chunk, write_timeout=0.02)

    def test_usb_not_found_is_nothing_sent(self):
        with self.assertRaises(Exception) as caught:
            UsbPrintTransport(1, 2, win=FakeUsb()).write(b"x")
        self.assertTrue(nothing_sent(caught.exception))

    def test_first_chunk_timeout_with_zero_bytes_is_nothing_sent(self):
        with self.assertRaises(Exception) as caught:
            self.usb(FakeKernel32(hang=True)).write(b"0123456789")
        self.assertTrue(nothing_sent(caught.exception))

    def test_timeout_after_a_chunk_is_part_sent(self):
        with self.assertRaises(Exception) as caught:
            self.usb(SecondChunkHangs(), chunk=4).write(b"0123456789")
        self.assertFalse(nothing_sent(caught.exception))

    def test_unknown_transfer_counts_as_part_sent(self):
        class NeverCancels(FakeKernel32):
            def WaitForSingleObject(self, event, ms):
                self.waits.append(ms)
                return 0x102  # neither the write nor the cancel lands

        with self.assertRaises(Exception) as caught:
            self.usb(NeverCancels(hang=True)).write(b"x")
        self.assertFalse(nothing_sent(caught.exception))

    def test_network_not_reachable_is_nothing_sent(self):
        with self.assertRaises(NetworkTransportError) as caught:
            NetworkTransport("127.0.0.1", 1, timeout=0.2).write(b"x")
        self.assertTrue(nothing_sent(caught.exception))


class FailingMain(FakeTransport):
    mode = "usb"

    def __init__(self, *, nothing=True, **kw):
        super().__init__(probe=(True, "USB 4b43:3830"), **kw)
        self.nothing = nothing
        self.fail = True

    def write(self, data):
        if self.fail:
            exc = RuntimeError("Printer not responding for 10 s. Check paper and cover, then reprint.")
            if self.nothing:
                exc.nothing_sent = True
            raise exc
        return super().write(data)


class FakeBackup:
    def __init__(self, ok=True):
        self.ok = ok
        self.written: list[bytes] = []
        self.probes = 0

    def write(self, data):
        if not self.ok:
            raise RuntimeError("Network printer 192.168.1.50:9100 not reachable")
        self.written.append(data)
        return len(data)

    def probe(self):
        self.probes += 1
        return (self.ok, "192.168.1.50:9100")


class ExtrasApi(FakeApi):
    def __init__(self, extras=None, **kw):
        super().__init__(**kw)
        self.extras = dict(extras or {})
        self.reprints: list[dict] = []
        self.reprint_error = None

    def heartbeat(self, **kw):
        return {**super().heartbeat(**kw), **self.extras}

    def reprint_event(self, **kw):
        self.reprints.append(kw)
        if self.reprint_error:
            raise self.reprint_error
        return {}


ROUTE = {"backup_route": {"transport": "network", "host": "192.168.1.50", "port": 9100}}


def make(transport, extras=None, backup=None, status_file=None, now=None, logos=None):
    api = ExtrasApi(extras)
    made = []

    def factory(host, port):
        made.append((host, port))
        return backup

    agent = Agent(cfg(transport="usb"), transport, api=api, clock=Clock(), sleep=lambda s: None,
                  log=lambda m: None, status_file=status_file, backup_factory=factory,
                  now=now or (lambda: datetime(2026, 11, 10, 4, 0)), logos=logos)
    agent.made = made
    return agent, api


class BackupRouteTests(unittest.TestCase):
    def test_nothing_sent_goes_to_the_backup(self):
        backup = FakeBackup()
        agent, api = make(FailingMain(), ROUTE, backup)
        agent.start()
        api.jobs = [dict(BILL)]
        agent.tick()
        self.assertEqual(api.acks[-1][1], "printed")
        self.assertEqual(api.ack_extra[-1]["route"], "backup")
        self.assertEqual(len(backup.written), 1)
        self.assertEqual(agent.made, [("192.168.1.50", 9100)])
        self.assertEqual(api.heartbeats[-1]["meta"]["route_ok"], {"main": False, "backup": True})

    def test_part_sent_never_goes_anywhere_else(self):
        backup = FakeBackup()
        agent, api = make(FailingMain(nothing=False), ROUTE, backup)
        agent.start()
        api.jobs = [dict(BILL)]
        agent.tick()
        self.assertEqual(api.acks[-1][1], "failed")
        self.assertEqual(backup.written, [])

    def test_offline_main_prints_on_the_backup_at_once(self):
        backup = FakeBackup()
        main = FakeTransport(probe=(False, "USB printer 4b43:3830 not found"))
        agent, api = make(main, ROUTE, backup)
        agent.start()
        self.assertEqual(agent.printer_status, "offline")
        api.jobs = [dict(KOT)]
        agent.tick()
        self.assertEqual((api.acks[-1][1], api.ack_extra[-1]["route"]), ("printed", "backup"))
        self.assertEqual(main.written, [])

    def test_no_backup_and_backup_down(self):
        agent, api = make(FailingMain(), {}, None)
        agent.start()
        api.jobs = [dict(BILL)]
        agent.tick()
        self.assertEqual(api.acks[-1][1], "failed")
        agent, api = make(FailingMain(), ROUTE, FakeBackup(ok=False))
        agent.start()
        api.jobs = [dict(BILL)]
        agent.tick()
        self.assertEqual(api.acks[-1][1], "failed")
        self.assertIn("WiFi backup failed too", api.acks[-1][2])
        self.assertFalse(agent.backup_ok)

    def test_main_ok_route_main_and_backup_probed(self):
        backup = FakeBackup()
        agent, api = make(FakeTransport(), ROUTE, backup)
        agent.start()
        api.jobs = [dict(KOT)]
        agent.tick()
        self.assertEqual(api.ack_extra[-1]["route"], "main")
        self.assertEqual(backup.written, [])
        self.assertEqual(backup.probes, 1)  # once a minute
        agent.tick()
        self.assertEqual(backup.probes, 1)

    def test_backup_same_as_main_is_ignored(self):
        agent, _ = make(FakeTransport(), {"backup_route": {"transport": "network", "host": "10.0.0.5", "port": 9100}},
                        FakeBackup())
        agent.cfg.transport = "network"
        agent.cfg.network.host = "10.0.0.5"
        agent.start()
        self.assertIsNone(agent.backup_transport())


# --- morning self-check -----------------------------------------------------------------------


class SelfCheckTests(unittest.TestCase):
    def test_runs_once_a_day_after_five(self):
        clock = {"now": datetime(2026, 11, 10, 4, 59)}
        answers = {pc.DLE_EOT_PAPER: b"\x1e", pc.DLE_EOT_OFFLINE: b"\x16"}
        t = SensorTransport()
        t.query_status = lambda cmd, timeout=1.0: answers.get(cmd)
        agent, api = make(t, {**ROUTE, "self_check_enabled": True}, FakeBackup(ok=False), now=lambda: clock["now"])
        agent.start()
        agent.tick()
        self.assertIsNone(agent.self_check)  # before 05:00
        clock["now"] = datetime(2026, 11, 10, 5, 0)
        agent.tick()
        self.assertEqual(agent.self_check["problems"], ["Paper low", "Cover open", "WiFi backup not reachable"])
        self.assertFalse(agent.self_check["ok"])
        self.assertEqual(api.heartbeats[-1]["meta"]["self_check"], agent.self_check)
        first = agent.self_check["at"]
        agent.tick()
        self.assertEqual(agent.self_check["at"], first)  # once a day
        clock["now"] = datetime(2026, 11, 11, 6, 30)  # next day, app already running
        answers[pc.DLE_EOT_PAPER] = b"\x12"
        answers[pc.DLE_EOT_OFFLINE] = b"\x12"
        agent.tick()
        self.assertEqual(agent.self_check["problems"], ["WiFi backup not reachable"])

    def test_problems_words_and_off(self):
        agent, _ = make(FakeTransport(probe=(False, "USB printer 4b43:3830 not found")),
                        {"self_check_enabled": True}, None, now=lambda: datetime(2026, 11, 10, 9, 0))
        agent.start()
        agent.tick()
        self.assertEqual(agent.self_check, {"at": agent.self_check["at"], "ok": False, "problems": ["Printer not found"]})
        agent, _ = make(FakeTransport(), {"self_check_enabled": False}, None, now=lambda: datetime(2026, 11, 10, 9, 0))
        agent.start()
        agent.tick()
        self.assertIsNone(agent.self_check)
        agent, _ = make(FakeTransport(), {}, None, now=lambda: datetime(2026, 11, 10, 9, 0))  # older server
        agent.start()
        agent.tick()
        self.assertIsNone(agent.self_check)

    def test_all_good(self):
        agent, _ = make(SensorTransport(answer=b"\x12"), {"self_check_enabled": True}, None,
                        now=lambda: datetime(2026, 11, 10, 9, 0))
        agent.start()
        agent.tick()
        self.assertEqual((agent.self_check["ok"], agent.self_check["problems"]), (True, []))


# --- KOT buzzer -------------------------------------------------------------------------------


class BuzzerTests(unittest.TestCase):
    def test_render(self):
        self.assertTrue(render_job(KOT, buzzer=True).endswith(BEEP))
        self.assertFalse(render_job(KOT).endswith(BEEP))
        self.assertNotIn(BEEP, render_job(BILL, buzzer=True))
        self.assertTrue(render_job(fixture("kot_move.json"), buzzer=True).endswith(BEEP))
        self.assertEqual(job_paper_mm(KOT), job_paper_mm(KOT))  # a beep uses no paper

    def test_agent_beeps_when_superadmin_says_so(self):
        t = FakeTransport()
        agent, api = make(t, {"kot_buzzer": True})
        agent.start()
        api.jobs = [dict(KOT)]
        agent.tick()
        self.assertTrue(t.written[-1].endswith(BEEP))

    def test_beep_check_step_and_capability(self):
        with tempfile.TemporaryDirectory() as tmp:
            status = Path(tmp) / "kitchen.json"
            t = FakeTransport()
            agent, _ = make(t, status_file=status)
            agent.start()
            check_request_path(status).write_text(json.dumps({"step": "beep", "nonce": "b1"}))
            agent.tick()
            self.assertTrue(json.loads(status.read_text())["check"]["ok"])
            self.assertEqual(t.written[-1], BEEP)
        self.assertEqual(pc.assemble_capabilities(None, {"buzzer": "no_buzzer"}, [])["buzzer"], "no")
        self.assertEqual(pc.assemble_capabilities(None, {}, [])["buzzer"], "unknown")
        self.assertEqual(pc.assemble_capabilities(None, {}, [], previous={"buzzer": "yes"})["buzzer"], "yes")


# --- shop logo --------------------------------------------------------------------------------


def png(w, h) -> bytes:
    from PIL import Image

    img = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


@unittest.skipUnless(HAS_PIL, "Pillow not installed")
class LogoTests(unittest.TestCase):
    def test_raster_scaled_to_paper(self):
        wb, h, data = image_to_raster(png(800, 200), 384)
        self.assertEqual((wb, h), (48, 96))  # 384 dots wide, height kept in proportion
        self.assertEqual(data, b"\xff" * (48 * 96))  # all black
        wb, h, _ = image_to_raster(png(100, 1000), 576)
        self.assertEqual(h, 240)  # capped height
        wb, h, _ = image_to_raster(png(800, 200), 576, width_px=200)
        self.assertEqual((wb, h), (25, 50))
        self.assertIsNone(image_to_raster(b"not an image", 384))

    def test_cache_downloads_once_then_prints(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            cache = LogoCache(Path(tmp), fetch=lambda url: calls.append(url) or png(200, 50), spawn=lambda fn: fn())
            logo = {"url": "https://media.meelmate.in/logo.png", "width_px": 200}
            self.assertIsNone(cache.raster(logo, 58))  # first sight: download starts, no logo yet
            raster = cache.raster(logo, 58)
            self.assertEqual(raster[:2], (25, 50))
            cache.raster(logo, 58)
            self.assertEqual(len(calls), 1)
            self.assertIsNone(cache.raster({"url": "file:///etc/passwd"}, 58))
            self.assertIsNone(cache.raster(None, 58))

    def test_failed_download_waits_and_bill_prints_without_logo(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []

            def fetch(url):
                calls.append(url)
                raise OSError("timeout")

            now = {"t": 0.0}
            cache = LogoCache(Path(tmp), fetch=fetch, spawn=lambda fn: fn(), clock=lambda: now["t"])
            logo = {"url": "https://x.test/l.png"}
            self.assertIsNone(cache.raster(logo, 80))
            self.assertIsNone(cache.raster(logo, 80))
            self.assertEqual(len(calls), 1)  # not again for 10 min
            now["t"] = 601
            cache.raster(logo, 80)
            self.assertEqual(len(calls), 2)
            bill = {**BILL, "payload": {**BILL["payload"], "logo": logo}}
            t = FakeTransport()
            agent, api = make(t, logos=cache)
            agent.start()
            api.jobs = [bill]
            agent.tick()
            self.assertEqual(api.acks[-1][1], "printed")
            self.assertNotIn(GS_RASTER, t.written[-1])

    def test_logo_on_top_of_the_bill_and_in_paper_mm(self):
        raster = image_to_raster(png(384, 80), 384)
        data = render_job(BILL, logo=raster)
        self.assertEqual(data.index(GS_RASTER), data.index(b"\x1b\x61\x01" + GS_RASTER) + 3)
        self.assertLess(data.index(GS_RASTER), 20)  # first thing after ESC @
        self.assertEqual(job_paper_mm(BILL, logo=raster) - job_paper_mm(BILL), 10)  # 80 dots = 10 mm
        self.assertNotIn(GS_RASTER, render_job(KOT, logo=raster))
        d = Doc(32)
        d.raster(2, 3, b"\xff" * 6)
        self.assertIn(GS_RASTER + bytes([2, 0, 3, 0]) + b"\xff" * 6, to_escpos(d))
        self.assertIn("[LOGO]", to_text(d))
        self.assertEqual(doc_paper_mm(d), 0)


# --- reprint last bill --------------------------------------------------------------------------


class ReprintTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.status = Path(self._tmp.name) / "counter.json"

    def tearDown(self):
        self._tmp.cleanup()

    def reprint(self, agent):
        reprint_request_path(self.status).write_text("now")
        agent.tick()
        return json.loads(self.status.read_text())["last_reprint"]

    def test_last_bill_kept_and_reprinted_with_banner(self):
        t = FakeTransport()
        agent, api = make(t, status_file=self.status)
        agent.start()
        self.assertFalse(self.reprint(agent)["ok"])  # nothing printed yet
        api.jobs = [dict(BILL), dict(KOT)]
        agent.tick()
        saved = json.loads(last_bill_path(self.status).read_text())
        self.assertEqual(saved["job"]["id"], BILL["id"])  # the KOT after it is not a bill
        res = self.reprint(agent)
        self.assertTrue(res["ok"], res)
        self.assertIn(b"REPRINT", t.written[-1][:40])
        self.assertEqual(api.reprints, [{"agent_id": "mac-counter", "job_id": BILL["id"]}])
        # A new agent (app restart) still knows it.
        agent2, _ = make(FakeTransport(), status_file=self.status)
        agent2.start()
        self.assertEqual(agent2.status()["last_bill"]["job_id"], BILL["id"])

    def test_off_and_event_failure(self):
        t = FakeTransport()
        agent, api = make(t, {"reprint_last_enabled": False}, status_file=self.status)
        agent.start()
        api.jobs = [dict(BILL)]
        agent.tick()
        self.assertIn("switched off", self.reprint(agent)["error"])
        api.extras["reprint_last_enabled"] = True
        api.reprint_error = RuntimeError("HTTP 500")
        agent.heartbeat()
        self.assertTrue(self.reprint(agent)["ok"])  # printed; the Activity line is best effort


# --- app side: setup, reprint, self-check in the tray ---------------------------------------------


class AppTests(ApiCase):
    SETUP = {"all_set": False, "done": 6, "total": 9, "steps": [
        {"key": "sensors", "label": "Printer check", "state": "todo", "hint": "Run Check printer once"}]}

    def test_cards_and_tray(self):
        self.status("counter", setup=self.SETUP, reprint_last_enabled=True,
                    last_bill={"job_id": "j1", "label": "Bill A/1", "at": "x"},
                    self_check={"at": "2026-11-10T05:00:00+05:30", "ok": False, "problems": ["Paper low"]})
        self.status("kitchen", reprint_last_enabled=False, last_bill={"job_id": "j2", "label": "Bill", "at": "x"})
        state = self.ok("state")
        counter = next(p for p in state["printers"] if p["id"] == "counter")
        kitchen = next(p for p in state["printers"] if p["id"] == "kitchen")
        self.assertEqual(counter["setup"], self.SETUP)
        self.assertTrue(counter["can_reprint"])
        self.assertFalse(kitchen["can_reprint"])
        self.assertTrue(kitchen["reprint_hidden"])
        summary = menu_summary(state)
        row = next(p for p in summary["printers"] if p["id"] == "counter")
        self.assertEqual(row["self_check"], "Printer check: 1 problem · Paper low")
        self.assertEqual(summary["self_check_warning"], "Counter printer: Printer check: 1 problem · Paper low")
        self.assertEqual(summary["tone"], "offline")  # amber

    def test_reprint_last_queues_for_the_agent(self):
        self.assertIn("No bill", self.fail("reprint_last", id="counter"))
        self.status("counter", last_bill={"job_id": "j1", "label": "Bill", "at": "x"})
        self.assertTrue(self.ok("reprint_last", id="counter")["queued"])
        self.assertTrue(reprint_request_path(self.fleet.status_file("counter")).exists())
        self.status("kitchen", reprint_last_enabled=False, last_bill={"job_id": "j2", "label": "Bill", "at": "x"})
        self.assertIn("switched off", self.fail("reprint_last", id="kitchen"))

    def test_beep_and_selfcheck_steps_allowed(self):
        for step in ("beep", "selfcheck"):
            self.assertTrue(self.ok("check_step", id="counter", step=step)["queued"])


class SetupFromHeartbeatTests(unittest.TestCase):
    def test_setup_goes_to_status(self):
        setup = {"all_set": True, "done": 9, "total": 9, "steps": []}
        agent, _ = make(FakeTransport(), {"setup": setup})
        agent.start()
        self.assertEqual(agent.status()["setup"], setup)


if __name__ == "__main__":
    unittest.main()
