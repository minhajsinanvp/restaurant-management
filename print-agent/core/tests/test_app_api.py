"""Printers window logic (0.10.x, print-agent.md § Printers window): ``PrintersApi`` with a fake
fleet and helper, printer search (``discovery``), test page on request and cutter options.
Run from print-agent/core:

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from meelmate_print import config as c  # noqa: E402
from meelmate_print import discovery  # noqa: E402
from meelmate_print.agent import Agent, test_request_path  # noqa: E402
from meelmate_print.app_api import PrintersApi, card_status, connection_label  # noqa: E402
from meelmate_print.render import Doc, GS_CUT_FULL, GS_CUT_PARTIAL, to_escpos  # noqa: E402

CONFIG = {
    "api_base": "https://api.meelmate.in/api/v1",
    "token": "tok-123",
    "agent_id": "counter-mac",
    "printers": [
        {"id": "counter", "name": "Counter printer", "agent_id": "counter-mac", "transport": "usb",
         "usb": {"vendor_id": 0x0456, "product_id": 0x0808}, "cash_drawer": True},
        {"id": "kitchen", "name": "Kitchen printer", "agent_id": "counter-mac-kitchen",
         "transport": "network", "network": {"host": "192.168.1.60", "port": 9100}, "paper": 80},
        {"id": "bar", "name": "Bar printer", "agent_id": "counter-mac-bar", "transport": "bluetooth",
         "bluetooth": {"method": "rfcomm", "address": "AA:BB:CC:DD:EE:FF"}, "enabled": False},
    ],
}


class FakeProc:
    def __init__(self, pid):
        self.pid = pid


class FakeSup:
    def __init__(self, pid, running=True):
        self.proc = FakeProc(pid)
        self.running = running
        self.last_error = "" if running else "Bluetooth link down"

    def restart_in(self):
        return None if self.running else 5


class FakeFleet:
    def __init__(self, status_dir: Path, running: dict[str, bool]):
        self.status_dir = status_dir
        self.supervisors = {pid: FakeSup(1000 + i, ok) for i, (pid, ok) in enumerate(running.items())}

    def status_file(self, printer_id):
        return self.status_dir / f"{printer_id}.json"

    def pid(self, printer_id):
        sup = self.supervisors.get(printer_id)
        return sup.proc.pid if sup else None


class ApiCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.cfg = self.dir / "config.yaml"
        c.write_raw(self.cfg, CONFIG)
        self.fleet = FakeFleet(self.dir / "status", {"counter": True, "kitchen": True})
        self.helper_calls: list[tuple] = []
        self.helper_result = (0, "ok")
        self.changes = 0
        self.checked: list[tuple] = []

        def run_helper(*args):
            self.helper_calls.append(args)
            if "--config" in args:  # the temp config must exist while the helper runs
                self.assertTrue(Path(args[args.index("--config") + 1]).exists())
            return self.helper_result

        def check(server, token, agent_id, **kw):
            self.checked.append((server, token, agent_id, kw))
            return {"name": "Nut.Mug", "slug": "nutmug"}

        self.connected = 0
        self.api = PrintersApi(
            self.cfg, fleet=self.fleet, run_helper=run_helper, check=check,
            on_change=self._changed, on_connected=self._connected, work_dir=self.dir / "work",
        )

    def tearDown(self):
        self._tmp.cleanup()

    def _changed(self):
        self.changes += 1

    def _connected(self):
        self.connected += 1

    def status(self, printer_id, **kw):
        data = {
            "pid": self.fleet.pid(printer_id), "state": "running", "api_ok": True,
            "shop": {"name": "Nut.Mug", "slug": "nutmug"}, "printer_status": "online",
            "printer_error": "", "paper_mm": 58, "paper_from": "config", "prints": ["Bills"],
            "routing": "stations", "last_job": None, "last_test": None, **kw,
        }
        path = self.fleet.status_file(printer_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def ok(self, method, **params):
        res = self.api.call(method, params)
        self.assertTrue(res["ok"], res)
        return res["data"]

    def fail(self, method, **params) -> str:
        res = self.api.call(method, params)
        self.assertFalse(res["ok"], res)
        return res["error"]

    def raw(self):
        return c.read_raw(self.cfg)


class StateTests(ApiCase):
    def test_cards(self):
        self.status("counter", prints=["Bills", "Cash drawer"])
        self.status("kitchen", printer_status="offline", printer_error="Network printer not reachable",
                    prints=["KOT"], paper_mm=80, paper_from="superadmin")
        state = self.ok("state")
        self.assertTrue(state["connected"])
        self.assertEqual(state["shop"]["name"], "Nut.Mug")
        self.assertEqual(state["computer_id"], "counter-mac")
        counter, kitchen, bar = state["printers"]
        self.assertEqual((counter["name"], counter["connection"]), ("Counter printer", "USB · 0456:0808"))
        self.assertEqual(counter["status"]["tone"], "online")
        self.assertEqual(counter["prints"], ["Bills", "Cash drawer"])
        self.assertEqual(kitchen["status"]["label"], "Printer is off or not reachable")
        self.assertEqual(kitchen["status"]["detail"], "Network printer not reachable")
        self.assertEqual(kitchen["paper"], {"mm": 80, "from": "superadmin", "config_mm": 80})
        self.assertEqual(kitchen["connection"], "WiFi / Ethernet · 192.168.1.60:9100")
        self.assertFalse(bar["enabled"])
        self.assertEqual(bar["status"]["tone"], "paused")
        self.assertIsNone(bar["prints"])
        self.assertEqual(state["warnings"], [])

    def test_stale_status_is_ignored(self):
        self.status("counter", pid=1)  # an agent that has stopped wrote it
        counter = self.ok("state")["printers"][0]
        self.assertEqual(counter["status"]["label"], "Starting…")
        self.assertIsNone(counter["prints"])

    def test_two_catch_all_printers_warn(self):
        self.status("counter", routing="all", prints=["Everything (not set up yet)"])
        self.status("kitchen", routing="all", prints=["Everything (not set up yet)"])
        [warning] = self.ok("state")["warnings"]
        self.assertEqual(warning["kind"], "catch_all")
        self.assertIn("Counter printer and Kitchen printer", warning["text"])
        self.assertIn("Ask MeelMate", warning["text"])

    def test_server_unreachable_said_once(self):
        self.status("counter", api_ok=False, api_error="network error: timed out")
        self.status("kitchen", api_ok=False, api_error="network error: timed out")
        state = self.ok("state")
        self.assertEqual(state["api_error"], "network error: timed out")
        self.assertEqual(state["printers"][0]["status"]["label"], "Can't reach MeelMate")

    def test_not_connected(self):
        c.write_raw(self.cfg, {"printers": []})
        state = self.ok("state")
        self.assertFalse(state["connected"])
        self.assertEqual(state["printers"], [])

    def test_card_status_words(self):
        entry = {"id": "x"}
        self.assertEqual(card_status(entry, None, connected=True, running=False, restart_in=5,
                                     agent_error="boom")["detail"], "boom Restarting in 5 s.")
        self.assertEqual(card_status(entry, None, connected=False, running=True)["label"],
                         "Not connected to MeelMate")
        self.assertEqual(connection_label({"transport": "dry-run"}), "Test mode (prints nothing)")


class EditTests(ApiCase):
    def test_connect_writes_list_and_checks_token(self):
        c.write_raw(self.cfg, {})
        self.assertIn("Paste the shop print token", self.fail("connect", server="", token=""))
        data = self.ok("connect", server="https://x.test/api/v1", token="tok-9", name="Front Mac")
        self.assertEqual(data["shop"]["slug"], "nutmug")
        raw = self.raw()
        self.assertEqual((raw["token"], raw["agent_id"], raw["printers"]), ("tok-9", "front-mac", []))
        self.assertEqual(self.checked[-1][2], "front-mac")
        self.assertEqual(self.checked[-1][3]["app"], "mac")
        self.assertEqual((self.changes, self.connected), (1, 1))
        self.ok("connect", server="", token="", name="")  # keep server + token on reconnect
        self.assertEqual(self.raw()["token"], "tok-9")

    def test_add_names_and_refuses_twins(self):
        choice = {"transport": "network", "network": {"host": "192.168.1.70", "port": 9100}}
        self.assertIn("Give the printer a name", self.fail("add", choice=choice, name=" "))
        self.assertIn("Pick a printer", self.fail("add", choice={"transport": "fax"}, name="X"))
        data = self.ok("add", choice=choice, name="Bar 2", paper=80)
        self.assertEqual(data, {"id": "bar-2", "agent_id": "counter-mac-bar-2"})
        stored = c.pick_printer(self.raw(), "bar-2")
        self.assertEqual((stored["paper"], stored["cash_drawer"]), (80, True))
        twin = {"transport": "usb", "usb": {"vendor_id": 0x0456, "product_id": 0x0808}}
        self.assertIn("already added as 'Counter printer'", self.fail("add", choice=twin, name="Again"))

    def test_rename_settings_pause_resume_remove(self):
        self.ok("rename", id="kitchen", name="Hot kitchen")
        self.ok("settings", id="kitchen", paper=58, print_qr=False, cut="partial", feed_before_cut=12)
        kitchen = c.pick_printer(self.raw(), "kitchen")
        self.assertEqual(
            (kitchen["name"], kitchen["paper"], kitchen["print_qr"], kitchen["cut"], kitchen["feed_before_cut"]),
            ("Hot kitchen", 58, False, "partial", 8),
        )
        self.assertEqual(kitchen["agent_id"], "counter-mac-kitchen")
        self.assertIn("can't be changed here", self.fail("settings", id="kitchen", cash_drawer=False))
        self.assertIn("full, partial or none", self.fail("settings", id="kitchen", cut="laser"))
        self.ok("pause", id="kitchen")
        self.assertIs(c.pick_printer(self.raw(), "kitchen")["enabled"], False)
        self.ok("resume", id="kitchen")
        self.assertNotIn("enabled", c.pick_printer(self.raw(), "kitchen"))
        self.ok("remove", id="kitchen")
        self.assertEqual([p["id"] for p in self.raw()["printers"]], ["counter", "bar"])
        self.assertIn("no longer in the list", self.fail("rename", id="kitchen", name="x"))
        self.assertEqual(self.changes, 5)  # rename, settings, pause, resume, remove

    def test_replace_keeps_the_agent_and_drops_the_old_connection(self):
        choice = {"transport": "network", "network": {"host": "192.168.1.90", "port": 9100}}
        self.ok("replace", id="counter", choice=choice)
        counter = c.pick_printer(self.raw(), "counter")
        self.assertEqual((counter["agent_id"], counter["transport"]), ("counter-mac", "network"))
        self.assertNotIn("usb", counter)
        self.assertEqual(counter["name"], "Counter printer")


class TestPageTests(ApiCase):
    def test_running_printer_gets_a_request_file(self):
        self.assertEqual(self.ok("test_page", id="counter"), {"queued": True})
        self.assertTrue(test_request_path(self.fleet.status_file("counter")).exists())
        self.assertEqual(self.helper_calls, [])

    def test_paused_printer_uses_the_helper(self):
        self.assertEqual(self.ok("test_page", id="bar"), {"sent": True})
        self.assertEqual(self.helper_calls[-1][:2], ("--test-page", "--config"))
        self.assertEqual(self.helper_calls[-1][-2:], ("--printer", "bar"))
        self.helper_result = (1, "starting\nBluetooth printer not reachable")
        self.assertEqual(self.fail("test_page", id="bar"), "Bluetooth printer not reachable")

    def test_new_printer_test_uses_a_temp_config(self):
        choice = {"transport": "network", "network": {"host": "10.0.0.5", "port": 9100}}
        self.assertEqual(self.ok("test_new", choice=choice, paper=80), {"sent": True})
        args = self.helper_calls[-1]
        path = Path(args[args.index("--config") + 1])
        self.assertFalse(path.exists())  # removed after the helper ran
        self.assertEqual(args[-2:], ("--printer", "test"))
        self.helper_result = (1, "Network printer 10.0.0.5:9100 not reachable")
        self.assertIn("not reachable", self.fail("test_new", choice=choice))


class DiscoverTests(ApiCase):
    def test_marks_printers_already_added(self):
        found = [
            {"kind": "usb", "key": "usb:0456:0808", "label": "USB printer"},
            {"kind": "usb", "key": "usb:0416:5011", "label": "POS-80"},
        ]
        self.helper_result = (0, "noise\n" + json.dumps(found))
        rows = self.ok("discover", kind="usb")
        self.assertEqual([r["added_as"] for r in rows], ["Counter printer", ""])
        self.assertEqual(self.helper_calls[-1], ("--discover", "usb"))

    def test_bluetooth_permission_message(self):
        self.helper_result = (134, "Abort trap: 134")
        self.assertIn("Allow Bluetooth", self.fail("discover", kind="bluetooth"))

    def test_parse_address(self):
        row = self.ok("parse_address", text="192.168.1.50:9101")
        self.assertEqual(row["key"], "net:192.168.1.50:9101")
        self.assertEqual(row["choice"]["network"]["port"], 9101)
        self.assertIn("not an IP address", self.fail("parse_address", text="my printer"))

    def test_unknown_method(self):
        self.assertIn("Unknown action", self.fail("format_disk"))


class FakeUsbDevice:
    def __init__(self, vid, pid, classes, device_class=0):
        self.idVendor, self.idProduct, self.bDeviceClass = vid, pid, device_class
        self._classes = classes
        self.iManufacturer = self.iProduct = 0

    def __iter__(self):
        return iter([[type("Intf", (), {"bInterfaceClass": cls})() for cls in self._classes]])


class DiscoveryTests(unittest.TestCase):
    def test_network_scan(self):
        answer = {"192.168.1.60", "192.168.1.35"}
        rows = discovery.scan_network(
            own_ips=["192.168.1.35"], port_open=lambda host, port, timeout: host in answer
        )
        self.assertEqual([r["label"] for r in rows],
                         ["Printer at 192.168.1.35 (this computer)", "Printer at 192.168.1.60"])
        self.assertEqual(rows[1]["choice"], {"transport": "network",
                                             "network": {"host": "192.168.1.60", "port": 9100, "timeout": 5.0}})
        self.assertEqual(discovery.scan_network(own_ips=[], port_open=lambda *a: True), [])

    def test_usb_printers_first_and_junk_skipped(self):
        devices = [
            FakeUsbDevice(0x046D, 0xC52B, [3]),          # Logitech receiver (HID): skipped
            FakeUsbDevice(0x05AC, 0x1234, [7]),          # Apple: skipped
            FakeUsbDevice(0x0416, 0x5011, [0xFF]),       # Winbond clone, vendor class: likely
            FakeUsbDevice(0x1A86, 0x7523, [0xFF]),       # USB serial adapter: other device
            FakeUsbDevice(0x0FE6, 0x811E, [7]),          # printer class
            FakeUsbDevice(0x0FE6, 0x811E, [7]),          # same model twice: listed once
        ]
        rows = discovery.list_usb(find_all=lambda: devices)
        self.assertEqual([(r["key"], r["likely"]) for r in rows], [
            ("usb:0416:5011", True), ("usb:0fe6:811e", True), ("usb:1a86:7523", False),
        ])
        self.assertEqual(rows[0]["choice"], {"transport": "usb", "usb": {"vendor_id": 0x0416, "product_id": 0x5011}})

    def test_bluetooth_choices(self):
        rows = discovery.bluetooth_choices([
            {"address": "66:32:d8:85:fb:52", "name": "BlueTooth Printer", "is_printer": False, "connected": True},
            {"address": "11:22:33:44:55:66", "name": "AirPods", "is_printer": False},
        ])
        self.assertEqual([r["label"] for r in rows], ["BlueTooth Printer", "AirPods"])
        self.assertTrue(rows[0]["likely"])
        self.assertFalse(rows[1]["likely"])
        self.assertEqual(rows[0]["key"], "bt:66:32:D8:85:FB:52")
        self.assertEqual(rows[0]["choice"]["bluetooth"]["method"], "rfcomm")


class FakeTransport:
    mode = "network"
    unconfigured = False

    def __init__(self, write_error=None):
        self.written: list[bytes] = []
        self.write_error = write_error

    def open(self):
        pass

    def write(self, data):
        if self.write_error:
            raise RuntimeError(self.write_error)
        self.written.append(data)
        return len(data)

    def close(self):
        pass

    def probe(self):
        return True, "printer"


class AgentTests(unittest.TestCase):
    def make(self, transport, **cfg_kw):
        tmp = tempfile.mkdtemp()
        status = Path(tmp) / "kitchen.json"
        cfg = c.config_from_raw({"token": "t", "agent_id": "a", "transport": "network",
                                 "network": {"host": "1.2.3.4"}, "paper": 80, **cfg_kw})
        cfg.name = "Kitchen printer"

        class Api:
            def heartbeat(self, **kw):
                return {"shop": {"name": "S", "slug": "s"}, "prints": ["KOT", "KOT: Bar"],
                        "routing": "stations", "paper_mm": None}

        agent = Agent(cfg, transport, api=Api(), status_file=status, log=lambda m: None,
                      sleep=lambda s: None)
        return agent, status

    def test_heartbeat_keeps_what_superadmin_set(self):
        agent, status = self.make(FakeTransport())
        agent.heartbeat()
        agent.write_status()
        data = json.loads(status.read_text())
        self.assertEqual((data["prints"], data["routing"]), (["KOT", "KOT: Bar"], "stations"))

    def test_test_request_prints_on_the_running_link(self):
        transport = FakeTransport()
        agent, status = self.make(transport, cut="partial")
        self.assertFalse(agent.handle_test_request())
        test_request_path(status).write_text("now")
        self.assertTrue(agent.handle_test_request())
        self.assertFalse(test_request_path(status).exists())
        [data] = transport.written
        self.assertIn(b"Kitchen printer", data)
        self.assertIn(b"WIFI TEST OK", data)
        self.assertIn(b"Paper 80mm - 48 columns", data)
        self.assertTrue(data.endswith(GS_CUT_PARTIAL))
        self.assertTrue(json.loads(status.read_text())["last_test"]["ok"])

    def test_failed_test_request_says_why(self):
        agent, status = self.make(FakeTransport(write_error="not reachable"))
        test_request_path(status).write_text("now")
        agent.handle_test_request()
        last = json.loads(status.read_text())["last_test"]
        self.assertEqual((last["ok"], last["error"]), (False, "not reachable"))
        self.assertEqual(agent.printer_status, "offline")


class OlderServerPrintsTests(unittest.TestCase):
    """A server without heartbeat ``prints``: the app works it out from the agent row."""

    def test_from_routing_and_stations(self):
        from meelmate_print.agent import prints_from_agent_row

        self.assertEqual(prints_from_agent_row({"routing": "none", "prints_nothing": True}), [])
        self.assertEqual(prints_from_agent_row({"routing": "all"}), ["Everything (not set up yet)"])
        stations = [
            {"name": "Bills", "is_receipt": True, "is_default_kitchen": False},
            {"name": "Kitchen", "is_receipt": False, "is_default_kitchen": True},
            {"name": "Bar", "is_receipt": False, "is_default_kitchen": False},
        ]
        self.assertEqual(prints_from_agent_row({"routing": "stations", "stations": stations}),
                         ["Bills", "KOT", "KOT: Bar"])
        self.assertIsNone(prints_from_agent_row({}))


class CutTests(unittest.TestCase):
    def doc(self):
        d = Doc(32)
        d.text("x")
        d.cut()
        return d

    def test_default_bytes_unchanged(self):
        self.assertEqual(to_escpos(self.doc()), to_escpos(self.doc(), cut="full", feed_before_cut=0))
        self.assertTrue(to_escpos(self.doc()).endswith(GS_CUT_FULL))

    def test_partial_none_and_feed(self):
        self.assertTrue(to_escpos(self.doc(), cut="partial").endswith(GS_CUT_PARTIAL))
        none = to_escpos(self.doc(), cut="none")
        self.assertNotIn(b"\x1d\x56", none)
        fed = to_escpos(self.doc(), feed_before_cut=3)
        self.assertTrue(fed.endswith(b"\n\n\n" + GS_CUT_FULL))
        self.assertTrue(to_escpos(self.doc(), feed_before_cut=99).endswith(b"\n" * 8 + GS_CUT_FULL))

    def test_config_values(self):
        cfg = c.config_from_raw({"cut": "PARTIAL", "feed_before_cut": "3"})
        self.assertEqual((cfg.cut, cfg.feed_before_cut), ("partial", 3))
        cfg = c.config_from_raw({"cut": "laser", "feed_before_cut": "x"})
        self.assertEqual((cfg.cut, cfg.feed_before_cut), ("full", 0))


if __name__ == "__main__":
    unittest.main()
