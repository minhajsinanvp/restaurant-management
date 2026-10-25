"""Mac printer (CUPS) transport, 1.0.0 (print-agent.md § Mac printer). ``lp`` / ``lpstat`` /
``cancel`` / ``lpoptions`` are a fake print system: no printer and no CUPS needed.

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from meelmate_print import config as c  # noqa: E402
from meelmate_print.__main__ import build_transport  # noqa: E402
from meelmate_print.app_api import connection_label  # noqa: E402
from meelmate_print.cups_transport import (  # noqa: E402
    CupsTransport,
    CupsTransportError,
    list_queues,
    queue_state,
)

IDLE = "printer XP_80C is idle.  enabled since Sat Oct 25 10:00:00 2026\n"
PAUSED = "printer XP_80C disabled since Sat Oct 25 10:00:00 2026 -\n\tThe printer is not connected.\n"


class FakeCups:
    """``pending_polls``: how many ``lpstat -o`` answers still list the job before it finishes.
    ``finish``: completed (True) or stopped (False). ``state``: lpstat -p text per poll."""

    def __init__(self, *, pending_polls=1, finish=True, states=None, lp_out="request id is XP_80C-42 (0 file(s))\n"):
        self.pending_polls = pending_polls
        self.finish = finish
        self.states = list(states or [])
        self.lp_out = lp_out
        self.calls: list[list[str]] = []
        self.data = b""

    def __call__(self, args, data=None, timeout=15.0):
        self.calls.append(args)
        if args[0] == "lp":
            self.data = data
            return (0 if "request id" in self.lp_out else 1), self.lp_out
        if args[:2] == ["lpstat", "-p"]:
            state = self.states.pop(0) if len(self.states) > 1 else (self.states[0] if self.states else IDLE)
            return 0, state
        if args[:2] == ["lpstat", "-o"]:
            if self.pending_polls > 0:
                self.pending_polls -= 1
                return 0, "XP_80C-42   dev   1024   Sat Oct 25 10:00:01 2026\n"
            return 0, ""
        if args[:3] == ["lpstat", "-W", "completed"]:
            return 0, "XP_80C-42   dev   1024   Sat Oct 25 10:00:01 2026\n" if self.finish else "XP_80C-41 dev 10 x\n"
        if args[0] == "cancel":
            return 0, ""
        if args[:2] == ["lpstat", "-v"]:
            return 0, (
                "device for XP_80C: usb://Printer/POS-80?serial=123\n"
                "device for HP_LaserJet: dnssd://HP%20LaserJet._ipp._tcp.local./\n"
            )
        if args[:2] == ["lpoptions", "-p"]:
            if args[2] == "XP_80C":
                return 0, "device-uri=usb://x printer-info='Xprinter XP-80C' printer-make-and-model='Xprinter XP-80C' printer-state=3\n"
            return 0, "printer-info='HP LaserJet' printer-make-and-model='HP LaserJet Pro M404'\n"
        return 1, f"unexpected {args}"


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def transport(fake, timeout=20.0):
    clock = Clock()
    return CupsTransport("XP_80C", timeout=timeout, run=fake, sleep=clock.sleep, clock=clock), clock


class StateTests(unittest.TestCase):
    def test_idle_paused_missing(self):
        self.assertEqual(queue_state("XP_80C", FakeCups(states=[IDLE])), (True, "Mac printer XP_80C"))
        ok, detail = queue_state("XP_80C", FakeCups(states=[PAUSED]))
        self.assertFalse(ok)
        self.assertEqual(detail, "Mac printer XP_80C is paused: The printer is not connected.")
        ok, detail = queue_state("Gone", FakeCups(states=[IDLE]))
        self.assertFalse(ok)
        self.assertIn("not found", detail)

    def test_open_raises_on_a_paused_queue(self):
        t, _ = transport(FakeCups(states=[PAUSED]))
        with self.assertRaisesRegex(CupsTransportError, "paused"):
            t.open()
        with self.assertRaisesRegex(CupsTransportError, "No Mac printer chosen"):
            CupsTransport(" ")


class WriteTests(unittest.TestCase):
    def test_raw_job_waits_until_completed(self):
        fake = FakeCups(pending_polls=3)
        t, clock = transport(fake)
        self.assertEqual(t.write(b"\x1b@hello"), 7)
        self.assertEqual(fake.calls[0], ["lp", "-d", "XP_80C", "-o", "raw", "-t", "MeelMate"])
        self.assertEqual(fake.data, b"\x1b@hello")
        self.assertEqual(clock.t, 1.5)  # three polls while it printed
        self.assertNotIn(["cancel", "XP_80C-42"], fake.calls)

    def test_printer_off_times_out_and_cancels(self):
        fake = FakeCups(pending_polls=999)
        t, _ = transport(fake, timeout=5)
        with self.assertRaisesRegex(CupsTransportError, "did not print within 5 s .*cancelled"):
            t.write(b"x")
        self.assertIn(["cancel", "XP_80C-42"], fake.calls)

    def test_queue_paused_while_waiting_cancels_at_once(self):
        fake = FakeCups(pending_polls=999, states=[PAUSED])
        t, clock = transport(fake)
        with self.assertRaisesRegex(CupsTransportError, "paused: The printer is not connected"):
            t.write(b"x")
        self.assertIn(["cancel", "XP_80C-42"], fake.calls)
        self.assertEqual(clock.t, 0.0)

    def test_stopped_job_is_not_printed(self):
        t, _ = transport(FakeCups(finish=False))
        with self.assertRaisesRegex(CupsTransportError, "did not print the slip"):
            t.write(b"x")

    def test_refused_by_lp(self):
        t, _ = transport(FakeCups(lp_out="lp: The printer or class does not exist.\n"))
        with self.assertRaisesRegex(CupsTransportError, "refused the slip: lp: The printer"):
            t.write(b"x")


class FindTests(unittest.TestCase):
    def test_receipt_printer_first(self):
        rows = list_queues(FakeCups())
        self.assertEqual([r["label"] for r in rows], ["Xprinter XP-80C", "HP LaserJet"])
        self.assertTrue(rows[0]["likely"])
        self.assertFalse(rows[1]["likely"])
        self.assertEqual(rows[0]["key"], "cups:XP_80C")
        self.assertEqual(rows[0]["detail"], "Mac printer · Xprinter XP-80C · usb")
        self.assertEqual(rows[0]["choice"], {"transport": "cups", "cups": {"queue": "XP_80C", "timeout": 20.0}})

    def test_no_cups(self):
        self.assertEqual(list_queues(lambda args, data=None, timeout=15.0: (1, "lpstat: No destinations added.")), [])


class ConfigTests(unittest.TestCase):
    def test_entry_key_label_and_transport(self):
        entry = {"id": "front", "transport": "cups", "cups": {"queue": "XP_80C", "timeout": 12}}
        self.assertEqual(c.printer_key(entry), "cups:XP_80C")
        self.assertEqual(c.default_printer_name(entry), "Mac printer")
        self.assertEqual(connection_label(entry), "Mac printer · XP_80C")
        cfg = c.config_from_raw({"transport": "cups", "cups": {"queue": "XP_80C", "timeout": 12}})
        transport_ = build_transport(cfg)
        self.assertIsInstance(transport_, CupsTransport)
        self.assertEqual((transport_.queue, transport_.timeout, transport_.mode), ("XP_80C", 12.0, "cups"))
        with self.assertRaises(SystemExit):
            build_transport(c.config_from_raw({"transport": "cups"}))
        raw = c.with_printers_list({"token": "t", "agent_id": "mac", "transport": "none"})
        raw, stored = c.add_printer(raw, {"name": "Front", **{k: entry[k] for k in ("transport", "cups")}})
        with self.assertRaisesRegex(c.ConfigError, "already added"):
            c.add_printer(raw, {"name": "Again", "transport": "cups", "cups": {"queue": "XP_80C"}})


if __name__ == "__main__":
    unittest.main()
