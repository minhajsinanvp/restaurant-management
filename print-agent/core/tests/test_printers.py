"""Several printers per computer (agent 0.10.0, print-agent.md § Several printers):
the ``printers:`` config, the per-printer fleet of agent children, the pretend LAN printer
and the CLI. Run from print-agent/core:

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from meelmate_print import config as c  # noqa: E402
from meelmate_print.app_support import Fleet  # noqa: E402
from meelmate_print.network_transport import NetworkTransport  # noqa: E402
from meelmate_print.preview import load_job  # noqa: E402
from meelmate_print.render import Doc, render_job, to_escpos  # noqa: E402
from meelmate_print.virtual_printer import VirtualPrinter, escpos_to_text, parse_listen  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"

# A 0.9.0 Mac app config: one Bluetooth printer, chosen in the menu.
LEGACY = {
    "api_base": "https://api.meelmate.in/api/v1",
    "token": "tok-123",
    "agent_id": "counter_mac",  # underscore: must survive (Superadmin routes by it)
    "poll_seconds": 2,
    "heartbeat_seconds": 10,
    "printer_check_seconds": 30,
    "transport": "bluetooth",
    "bluetooth": {"method": "rfcomm", "address": "66:32:D8:85:FB:52", "channel": 0},
    "device_label": "BlueTooth Printer",
    "paper": 58,
    "cash_drawer": True,
    "stations": [],
    "custom_key": "kept",
}

THREE = {
    "api_base": "https://api.meelmate.in/api/v1",
    "token": "tok-123",
    "agent_id": "counter-mac",
    "poll_seconds": 2,
    "branch": "main",
    "printers": [
        {
            "id": "counter", "name": "Counter printer", "agent_id": "counter-mac",
            "transport": "usb", "usb": {"vendor_id": 0x0456, "product_id": 0x0808},
            "cash_drawer": True, "paper": 58,
        },
        {
            "id": "kitchen", "name": "Kitchen printer", "agent_id": "counter-mac-kitchen",
            "transport": "network", "network": {"host": "192.168.1.60", "port": 9100},
            "cash_drawer": False, "paper": 80, "kot_layout": {"default": {"big_items": True}},
        },
        {
            "id": "bar", "name": "Bar printer", "agent_id": "counter-mac-bar",
            "transport": "bluetooth", "bluetooth": {"address": "AA:BB:CC:DD:EE:FF"},
            "cash_drawer": False, "branch": "annex",
        },
    ],
}


class TempConfig(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.path = self.dir / "config.yaml"

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, raw: dict) -> Path:
        c.write_raw(self.path, raw)
        return self.path


class LoadTests(TempConfig):
    def test_single_printer_file_loads_as_before(self):
        cfg = c.load_config(self.write(LEGACY))
        self.assertEqual(cfg.printer_id, "main")
        self.assertEqual(cfg.agent_id, "counter_mac")
        self.assertEqual(cfg.device_label, "BlueTooth Printer")
        self.assertEqual(cfg.transport, "bluetooth")
        self.assertEqual(cfg.bluetooth.address, "66:32:D8:85:FB:52")
        self.assertEqual(cfg.name, "BlueTooth Printer")
        # --printer main also works on an old file
        self.assertEqual(c.load_config(self.path, "main").agent_id, "counter_mac")

    def test_each_printer_gets_shared_keys_and_its_own(self):
        self.write(THREE)
        kitchen = c.load_config(self.path, "kitchen")
        self.assertEqual(kitchen.agent_id, "counter-mac-kitchen")
        self.assertEqual(kitchen.device_label, "Kitchen printer")
        self.assertEqual(kitchen.name, "Kitchen printer")
        self.assertEqual(kitchen.transport, "network")
        self.assertEqual(kitchen.network.host, "192.168.1.60")
        self.assertEqual((kitchen.paper_mm, kitchen.cols), (80, 48))
        self.assertFalse(kitchen.cash_drawer)
        self.assertEqual(kitchen.kot_layout, {"default": {"big_items": True}})
        self.assertEqual(kitchen.token, "tok-123")
        self.assertEqual(kitchen.branch, "main")  # shared
        self.assertEqual(c.load_config(self.path, "bar").branch, "annex")  # own wins
        counter = c.load_config(self.path, "counter")
        self.assertEqual(counter.transport, "usb")
        self.assertTrue(counter.cash_drawer)
        self.assertEqual(counter.paper_mm, 58)

    def test_printer_keys_never_leak_from_the_top(self):
        raw = {**THREE, "transport": "usb", "cash_drawer": True, "paper": 80}
        kitchen = c.load_config(self.write(raw), "kitchen")
        self.assertEqual(kitchen.transport, "network")
        self.assertFalse(kitchen.cash_drawer)
        bar = c.load_config(self.path, "bar")
        self.assertEqual(bar.paper_mm, 58)  # its own default, not the stray top-level 80

    def test_which_printer(self):
        self.write(THREE)
        with self.assertRaisesRegex(c.ConfigError, "several printers.*--printer"):
            c.load_config(self.path)
        with self.assertRaisesRegex(c.ConfigError, "No printer 'nope'.*counter, kitchen, bar"):
            c.load_config(self.path, "nope")
        one = {**THREE, "printers": [THREE["printers"][1], {**THREE["printers"][2], "enabled": False}]}
        self.assertEqual(c.load_config(self.write(one)).printer_id, "kitchen")
        with self.assertRaisesRegex(c.ConfigError, "No printer in config.yaml yet"):
            c.load_config(self.write({**THREE, "printers": []}))

    def test_entry_without_agent_id_gets_computer_dash_id(self):
        raw = {**THREE, "printers": [{"id": "Front Desk", "transport": "usb"}]}
        cfg = c.load_config(self.write(raw))
        self.assertEqual(cfg.printer_id, "front-desk")
        self.assertEqual(cfg.agent_id, "counter-mac-front-desk")
        self.assertEqual(cfg.name, "USB printer")


class EditTests(unittest.TestCase):
    def test_migration_keeps_agent_id_and_other_keys(self):
        out = c.with_printers_list(LEGACY)
        self.assertEqual(out["agent_id"], "counter_mac")
        self.assertEqual(out["custom_key"], "kept")
        self.assertNotIn("transport", out)
        self.assertNotIn("bluetooth", out)
        [entry] = out["printers"]
        self.assertEqual(entry["id"], "main")
        self.assertEqual(entry["agent_id"], "counter_mac")
        self.assertEqual(entry["name"], "BlueTooth Printer")
        self.assertEqual(entry["bluetooth"]["address"], "66:32:D8:85:FB:52")
        self.assertTrue(entry["cash_drawer"])
        # Same printer, same agent: the migrated file prints exactly as before.
        before = c.config_from_raw(c.printer_raw(LEGACY, c.pick_printer(LEGACY, None)))
        after = c.config_from_raw(c.printer_raw(out, entry))
        self.assertEqual(
            (after.agent_id, after.transport, after.bluetooth, after.paper_mm, after.cash_drawer),
            (before.agent_id, before.transport, before.bluetooth, before.paper_mm, before.cash_drawer),
        )
        self.assertEqual(c.with_printers_list(out), out)  # already a list: unchanged

    def test_migration_without_a_printer_is_an_empty_list(self):
        out = c.with_printers_list({"token": "t", "agent_id": "mac", "transport": "none", "paper": 58})
        self.assertEqual(out["printers"], [])
        self.assertEqual(out["agent_id"], "mac")

    def test_generic_old_labels_become_readable_names(self):
        for label, transport, name in (
            ("usb-printer", "usb", "USB printer"),
            ("192.168.1.50:9100", "network", "Network printer"),
            ("foodchow-auto", "auto", "Printer"),
            ("Kitchen Epson", "network", "Kitchen Epson"),
        ):
            entry = c.legacy_printer({"transport": transport, "device_label": label})
            self.assertEqual(entry["name"], name, label)

    def test_first_added_printer_takes_the_computer_agent_id(self):
        raw = c.with_printers_list({"token": "t", "agent_id": "counter-mac", "transport": "none"})
        raw, first = c.add_printer(raw, {"name": "Counter printer", "transport": "usb"})
        self.assertEqual((first["id"], first["agent_id"]), ("counter-printer", "counter-mac"))
        raw, second = c.add_printer(raw, {"name": "Kitchen", "transport": "network",
                                          "network": {"host": "10.0.0.5"}})
        self.assertEqual((second["id"], second["agent_id"]), ("kitchen", "counter-mac-kitchen"))
        raw, third = c.add_printer(raw, {"name": "Kitchen", "transport": "network",
                                         "network": {"host": "10.0.0.6"}})
        self.assertEqual((third["id"], third["agent_id"]), ("kitchen-2", "counter-mac-kitchen-2"))
        self.assertEqual([p["id"] for p in raw["printers"]], ["counter-printer", "kitchen", "kitchen-2"])

    def test_same_physical_printer_twice_is_refused(self):
        raw = THREE
        for entry in (
            {"name": "Again", "transport": "usb", "usb": {"vendor_id": "0x0456", "product_id": 2056}},
            {"name": "Again", "transport": "network", "network": {"host": "192.168.1.60"}},
            {"name": "Again", "transport": "bluetooth", "bluetooth": {"address": "aa:bb:cc:dd:ee:ff"}},
        ):
            with self.assertRaisesRegex(c.ConfigError, "already added"):
                c.add_printer(raw, entry)
        c.add_printer(raw, {"name": "Other", "transport": "network", "network": {"host": "192.168.1.61"}})

    def test_update_keeps_id_and_agent_id(self):
        out = c.update_printer(THREE, "kitchen", {
            "id": "x", "agent_id": "hijack", "name": "Hot kitchen",
            "network": {"host": "192.168.1.70", "port": 9100}, "kot_layout": None,
        })
        kitchen = c.pick_printer(out, "kitchen")
        self.assertEqual(kitchen["agent_id"], "counter-mac-kitchen")
        self.assertEqual(kitchen["name"], "Hot kitchen")
        self.assertEqual(kitchen["network"]["host"], "192.168.1.70")
        self.assertNotIn("kot_layout", kitchen)
        with self.assertRaisesRegex(c.ConfigError, "already added as 'Counter printer'"):
            c.update_printer(THREE, "kitchen", {"transport": "usb", "usb": {"vendor_id": 0x456, "product_id": 0x808}})
        with self.assertRaises(c.ConfigError):
            c.update_printer(THREE, "nope", {"name": "x"})

    def test_remove(self):
        out = c.remove_printer(THREE, "kitchen")
        self.assertEqual([p["id"] for p in out["printers"]], ["counter", "bar"])

    def test_signature_changes_only_for_the_changed_printer(self):
        sig = {p["id"]: c.printer_signature(THREE, p) for p in c.printer_entries(THREE)}
        out = c.update_printer(THREE, "kitchen", {"paper": 58})
        after = {p["id"]: c.printer_signature(out, p) for p in c.printer_entries(out)}
        self.assertEqual([k for k in sig if sig[k] != after[k]], ["kitchen"])
        token = {**THREE, "token": "new"}
        after = {p["id"]: c.printer_signature(token, p) for p in c.printer_entries(token)}
        self.assertTrue(all(sig[k] != after[k] for k in sig))  # new token: all restart


class FakeProc:
    _next_pid = 5000

    def __init__(self, cmd):
        FakeProc._next_pid += 1
        self.pid = FakeProc._next_pid
        self.cmd = cmd
        self.code = None

    def poll(self):
        return self.code

    def terminate(self):
        self.code = -15

    def kill(self):
        self.code = -9

    def wait(self, timeout=None):
        return self.code


class FleetTests(TempConfig):
    def make(self):
        self.procs: list[FakeProc] = []

        def popen(cmd, **kw):
            proc = FakeProc(cmd)
            self.procs.append(proc)
            return proc

        return Fleet(
            lambda pid: ["agent", "--run", "--printer", pid],
            status_dir=self.dir / "status", log_dir=self.dir / "logs", popen=popen,
            clock=lambda: 0.0, wall=lambda: 0.0,
        )

    def running(self, fleet):
        return sorted(pid for pid in fleet.supervisors if fleet.running(pid))

    def test_one_child_per_enabled_printer(self):
        fleet = self.make()
        fleet.sync(THREE)
        self.assertEqual(self.running(fleet), ["bar", "counter", "kitchen"])
        self.assertEqual({p.cmd[-1] for p in self.procs}, {"counter", "kitchen", "bar"})
        self.assertEqual(fleet.status_file("bar"), self.dir / "status" / "bar.json")
        self.assertEqual(fleet.log_file("bar"), self.dir / "logs" / "printer-bar.log")

    def test_change_restarts_only_that_printer(self):
        fleet = self.make()
        fleet.sync(THREE)
        pids = {pid: fleet.pid(pid) for pid in fleet.supervisors}
        fleet.sync(c.update_printer(THREE, "kitchen", {"paper": 58}))
        self.assertNotEqual(fleet.pid("kitchen"), pids["kitchen"])
        self.assertEqual(fleet.pid("counter"), pids["counter"])
        self.assertEqual(fleet.pid("bar"), pids["bar"])
        fleet.sync(c.update_printer(THREE, "kitchen", {"paper": 58}))  # no change: no restart
        self.assertEqual(len(self.procs), 4)

    def test_removed_and_paused_printers_stop(self):
        fleet = self.make()
        fleet.sync(THREE)
        bar = self.procs[-1]
        fleet.sync(c.update_printer(c.remove_printer(THREE, "kitchen"), "bar", {"enabled": False}))
        self.assertEqual(self.running(fleet), ["counter"])
        self.assertEqual(bar.code, -15)
        fleet.sync({**THREE, "printers": []})
        self.assertEqual(self.running(fleet), [])

    def test_pause_for_test_page_then_resume(self):
        fleet = self.make()
        fleet.sync(THREE)
        fleet.pause("counter")
        self.assertFalse(fleet.running("counter"))
        self.assertTrue(fleet.running("kitchen"))
        fleet.resume("counter")
        self.assertTrue(fleet.running("counter"))
        fleet.stop_all()
        self.assertEqual(self.running(fleet), [])


class VirtualPrinterTests(unittest.TestCase):
    def test_escpos_back_to_text(self):
        doc = Doc(32)
        doc.text("MEELMATE", align="c", size="big")
        doc.text("Kitchen printer", bold=True)
        doc.qr("upi://pay?pa=shop@okaxis&am=231.00")
        doc.drawer(0)
        doc.cut()
        text = escpos_to_text(to_escpos(doc))
        self.assertIn("MEELMATE\n", text)
        self.assertIn("Kitchen printer\n", text)
        self.assertIn("[QR upi://pay?pa=shop@okaxis&am=231.00]", text)
        self.assertIn("[OPEN DRAWER pin 2]", text)
        self.assertIn("~" * 32, text)
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\x1d", text)

    def test_real_bill_and_kot_read_back(self):
        bill = escpos_to_text(render_job(load_job(FIXTURES / "bill_gst.json"), cols=32))
        kot = escpos_to_text(render_job(load_job(FIXTURES / "kot_bar.json"), cols=32))
        self.assertIn("TAX INVOICE", bill)
        self.assertIn("BILL AMOUNT", bill)
        self.assertIn("BAR", kot)
        for text in (bill, kot):
            self.assertTrue(all(ch == "\n" or 32 <= ord(ch) < 127 for ch in text))

    def test_listen_address(self):
        self.assertEqual(parse_listen("9101"), ("127.0.0.1", 9101))
        self.assertEqual(parse_listen("0.0.0.0:9102"), ("0.0.0.0", 9102))

    def test_network_transport_prints_onto_the_pretend_printer(self):
        with tempfile.TemporaryDirectory() as tmp:
            slips = []
            printer = VirtualPrinter(Path(tmp), port=0, idle_seconds=0.2,
                                     on_slip=lambda path, text: slips.append((path, text)))
            printer.serve_in_background()
            try:
                doc = Doc(32)
                doc.text("KOT 7 - T4", bold=True)
                doc.cut()
                NetworkTransport("127.0.0.1", printer.port, 2.0).write(to_escpos(doc))
                deadline = time.time() + 5
                while not slips and time.time() < deadline:
                    time.sleep(0.05)
            finally:
                printer.stop()
            self.assertEqual(len(slips), 1)
            path, text = slips[0]
            self.assertIn("KOT 7 - T4", text)
            self.assertEqual(path.read_text(encoding="utf-8"), text)
            self.assertTrue(path.with_suffix(".bin").read_bytes().startswith(b"\x1b\x40"))


class CliTests(TempConfig):
    def run_cli(self, *args) -> str:
        from meelmate_print.__main__ import main

        out = io.StringIO()
        with redirect_stdout(out):
            main(["--config", str(self.path), *args])
        return out.getvalue()

    def test_list_printers(self):
        self.write(THREE)
        printers = json.loads(self.run_cli("--list-printers"))
        self.assertEqual([p["id"] for p in printers], ["counter", "kitchen", "bar"])
        self.assertEqual(printers[1], {
            "id": "kitchen", "name": "Kitchen printer", "agent_id": "counter-mac-kitchen",
            "transport": "network", "key": "net:192.168.1.60:9100", "enabled": True,
        })
        self.write(LEGACY)
        [main] = json.loads(self.run_cli("--list-printers"))
        self.assertEqual((main["id"], main["agent_id"], main["key"]),
                         ("main", "counter_mac", "bt:66:32:D8:85:FB:52"))

    def test_test_page_needs_a_printer_when_there_are_several(self):
        self.write(THREE)
        with self.assertRaisesRegex(SystemExit, "several printers"):
            self.run_cli("--test-page")

    def test_test_page_on_one_printer_of_several(self):
        raw = c.update_printer(THREE, "kitchen", {"transport": "dry-run"})
        self.write(raw)
        out = self.run_cli("--test-page", "--printer", "kitchen")
        self.assertIn("test-page transport=dry-run paper=80mm/48col", out)
        self.assertIn("test page sent", out)

    def test_preview_with_several_printers_needs_no_printer(self):
        self.write(THREE)
        out = self.run_cli("--preview", str(FIXTURES / "kot_bar.json"), "--width", "58")
        self.assertIn("B A R", out)  # big text, double width
        self.assertIn("Kot No ORD-0081", out)


class MacChoiceTests(unittest.TestCase):
    """The 0.10.0 Mac menu's Printer ▸ acts on the first printer (mac_support, no AppKit)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = mock.patch.dict(os.environ, {"MEELMATE_PRINT_HOME": self._tmp.name})
        self._env.start()
        from meelmate_print import mac_support

        self.ms = mac_support

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def test_choice_replaces_the_first_printer_keeping_its_agent(self):
        choice = self.ms.set_network_printer(self.ms.first_printer(LEGACY) or {}, host="10.0.0.9", port=9100)
        out = self.ms.apply_printer_choice(LEGACY, choice, "Network printer")
        [entry] = out["printers"]
        self.assertEqual((entry["id"], entry["agent_id"]), ("main", "counter_mac"))
        self.assertEqual(entry["transport"], "network")
        self.assertEqual(entry["network"]["host"], "10.0.0.9")
        self.assertEqual(entry["name"], "Network printer")
        self.assertNotIn("device_label", entry)

    def test_first_choice_after_connect_adds_the_printer(self):
        raw = c.with_printers_list(self.ms.set_connection(
            {}, api_base="https://api.meelmate.in/api/v1", token="t", agent_id="Counter Mac"))
        self.assertEqual(raw["printers"], [])
        self.assertIsNone(self.ms.first_printer(raw))
        out = self.ms.apply_printer_choice(raw, self.ms.set_usb_printer({}), "USB printer")
        [entry] = out["printers"]
        self.assertEqual(entry["agent_id"], "counter-mac")
        self.assertEqual(entry["usb"], {"vendor_id": 0x0456, "product_id": 0x0808})

    def test_reconnect_on_a_list_adds_no_printer_keys_on_top(self):
        out = self.ms.set_connection(THREE, api_base="https://x/api/v1", token="new", agent_id="counter-mac")
        self.assertNotIn("transport", out)
        self.assertNotIn("paper", out)
        self.assertEqual(out["printers"], THREE["printers"])

    def test_worst_tone(self):
        self.assertEqual(self.ms.worst_tone(["online", "offline", "online"]), "offline")
        self.assertEqual(self.ms.worst_tone(["online", "error"]), "error")
        self.assertEqual(self.ms.worst_tone(["online"]), "online")
        self.assertEqual(self.ms.worst_tone([]), "idle")


if __name__ == "__main__":
    unittest.main()
