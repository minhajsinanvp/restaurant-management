"""Agent loop 0.6.0: printer check, heartbeat printer_status, status file — run from
print-agent/macos:

    python -m unittest discover -s tests -v

API, transport, clock and IOBluetooth are fakes: no server, printer or pyobjc needed.
"""
from __future__ import annotations

import io
import json
import socket
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from meelmate_print.agent import Agent, UnconfiguredTransport, job_label, offline_job_error  # noqa: E402
from meelmate_print.api import PrintApiError  # noqa: E402
from meelmate_print.config import (  # noqa: E402
    AgentConfig,
    BluetoothConfig,
    NetworkConfig,
    UsbConfig,
)
from meelmate_print.network_transport import NetworkTransport  # noqa: E402
from meelmate_print.rfcomm_transport import RfcommTransport, paired_devices  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SHOP = {"name": "Demo Cafe", "slug": "democafe"}


def cfg(**kw) -> AgentConfig:
    base = dict(
        api_base="http://test/api/v1", tenant_slug="", token="t", poll_seconds=2,
        heartbeat_seconds=10, agent_id="mac-counter", device_label="BlueTooth Printer",
        transport="bluetooth", usb=UsbConfig(0x0456, 0x0808), bluetooth=BluetoothConfig(),
        network=NetworkConfig(), printer_check_seconds=30,
    )
    base.update(kw)
    return AgentConfig(**base)


def fixture(name: str) -> dict:
    """A fixture as the poll returns it (fixtures carry no job id)."""
    job = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    job.setdefault("id", f"job-{name}")
    return job


class FakeApi:
    def __init__(self, jobs=None, heartbeat_error=None, poll_error=None):
        self.jobs = list(jobs or [])
        self.heartbeat_error = heartbeat_error
        self.poll_error = poll_error
        self.heartbeats: list[dict] = []
        self.acks: list[tuple] = []
        self.polls = 0

    def heartbeat(self, **kw):
        self.heartbeats.append(kw)
        if self.heartbeat_error:
            raise PrintApiError(self.heartbeat_error)
        return {"agent_id": kw["agent_id"], "is_online": True, "shop": SHOP}

    def list_pending(self, limit=10):
        self.polls += 1
        if self.poll_error:
            raise PrintApiError(self.poll_error)
        jobs, self.jobs = self.jobs, []
        return jobs

    def ack(self, job_id, *, status, error_message="", device_label="", **extra):
        self.acks.append((job_id, status, error_message))
        self.ack_extra = getattr(self, "ack_extra", [])
        self.ack_extra.append(extra)
        return {}


class FakeTransport:
    mode = "bluetooth"

    def __init__(self, probe=(True, "BlueTooth Printer"), open_error=None, write_error=None):
        self.probe_result = probe
        self.open_error = open_error
        self.write_error = write_error
        self.opens = self.closes = self.probes = 0
        self.written: list[bytes] = []

    def open(self):
        self.opens += 1
        if self.open_error:
            raise RuntimeError(self.open_error)

    def probe(self):
        self.probes += 1
        return self.probe_result

    def write(self, data):
        if self.write_error:
            raise RuntimeError(self.write_error)
        self.written.append(data)
        return len(data)

    def close(self):
        self.closes += 1


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make_agent(transport=None, api=None, status_file=None, **cfg_kw):
    clock = Clock()
    agent = Agent(
        cfg(**cfg_kw), transport or FakeTransport(), api=api or FakeApi(),
        status_file=status_file, app="mac", clock=clock, sleep=lambda s: None,
        log=lambda msg: None,
    )
    return agent, clock


class StartTests(unittest.TestCase):
    def test_start_checks_printer_then_heartbeats_online_with_meta(self):
        agent, _ = make_agent()
        agent.start()
        hb = agent.api.heartbeats[-1]
        self.assertEqual(hb["printer_status"], "online")
        self.assertEqual(hb["agent_version"], "1.2.8")
        self.assertEqual(hb["meta"]["paper_mm"], 58)  # config paper until Superadmin says otherwise
        self.assertEqual(hb["meta"]["printer_name"], "BlueTooth Printer")
        self.assertEqual(hb["meta"]["printer_error"], "")
        self.assertEqual(hb["meta"]["app"], "mac")
        self.assertTrue(hb["meta"]["printer_checked_at"])
        self.assertEqual(agent.shop, SHOP)
        self.assertTrue(agent.api_ok)
        self.assertEqual(agent.state, "running")

    def test_printer_missing_at_start_does_not_stop_the_agent(self):
        t = FakeTransport(open_error="Printer 66-32 is not paired with this Mac.")
        agent, _ = make_agent(transport=t)
        agent.start()
        hb = agent.api.heartbeats[-1]
        self.assertEqual(hb["printer_status"], "offline")
        self.assertIn("not paired", hb["meta"]["printer_error"])
        self.assertEqual(agent.state, "running")

    def test_probe_failure_is_offline_and_drops_transport(self):
        t = FakeTransport(probe=(False, "BlueTooth Printer not reachable"))
        agent, _ = make_agent(transport=t)
        agent.start()
        self.assertEqual(agent.printer_status, "offline")
        self.assertEqual(agent.printer_error, "BlueTooth Printer not reachable")
        self.assertEqual(t.closes, 1)
        self.assertFalse(agent.transport_open)

    def test_unconfigured_is_unknown_and_never_polls(self):
        agent, _ = make_agent(transport=UnconfiguredTransport())
        agent.start()
        agent.tick()
        hb = agent.api.heartbeats[-1]
        self.assertEqual(hb["printer_status"], "unknown")
        self.assertIn("No printer chosen", hb["meta"]["printer_error"])
        self.assertEqual(agent.api.polls, 0)

    def test_heartbeat_failure_is_reported_not_raised(self):
        agent, _ = make_agent(api=FakeApi(heartbeat_error="HTTP 401: Invalid print agent token"))
        agent.start()
        self.assertFalse(agent.api_ok)
        self.assertIn("401", agent.api_error)
        self.assertIsNone(agent.shop)


class JobTests(unittest.TestCase):
    def test_printed_job_acks_printing_then_printed(self):
        job = fixture("kot_bar.json")
        agent, _ = make_agent(api=FakeApi(jobs=[job]))
        agent.start()
        self.assertEqual(agent.tick(), 1)
        statuses = [a[1] for a in agent.api.acks]
        self.assertEqual(statuses, ["printing", "printed"])
        self.assertEqual(agent.last_job["status"], "printed")
        self.assertEqual(agent.last_job["label"], job_label(job))
        self.assertEqual(agent.printer_status, "online")
        self.assertEqual(len(agent.transport.written), 1)

    def test_write_failure_fails_job_marks_printer_offline_and_heartbeats_now(self):
        t = FakeTransport(write_error="RFCOMM channel 2 open failed (0xe00002bc)")
        agent, _ = make_agent(transport=t, api=FakeApi(jobs=[fixture("kot_new.json")]))
        agent.start()
        before = len(agent.api.heartbeats)
        agent.tick()
        job_id, status, error = agent.api.acks[-1]
        self.assertEqual(status, "failed")
        self.assertIn("RFCOMM channel 2", error)
        self.assertEqual(agent.printer_status, "offline")
        self.assertFalse(agent.transport_open)
        # status flip → heartbeat in the same tick, not 10 s later
        self.assertEqual(len(agent.api.heartbeats), before + 1)
        self.assertEqual(agent.api.heartbeats[-1]["printer_status"], "offline")

    def test_reopens_transport_for_next_job_after_failure(self):
        t = FakeTransport(write_error="boom")
        api = FakeApi(jobs=[fixture("kot_new.json")])
        agent, clock = make_agent(transport=t, api=api)
        agent.start()
        agent.tick()
        t.write_error = None
        api.jobs = [fixture("kot_addon.json")]
        clock.t += 2  # the offline re-check finds the printer again first
        agent.tick()
        self.assertEqual(api.acks[-1][1], "printed")
        self.assertEqual(agent.printer_status, "online")
        self.assertEqual(t.opens, 2)

    def test_render_failure_fails_job_but_printer_stays_online(self):
        bad = {"id": "j1", "kind": "bill", "payload": {"lines": "not-a-list", "supplier": 5}}
        agent, _ = make_agent(api=FakeApi(jobs=[bad]))
        agent.start()
        import meelmate_print.agent as agent_mod

        real = agent_mod.render_job
        agent_mod.render_job = lambda *a, **k: (_ for _ in ()).throw(ValueError("bad payload"))
        try:
            agent.tick()
        finally:
            agent_mod.render_job = real
        self.assertEqual(agent.api.acks[-1][1], "failed")
        self.assertIn("Render failed", agent.api.acks[-1][2])
        self.assertEqual(agent.printer_status, "online")


class OfflineJobTests(unittest.TestCase):
    """1.2.4 (print-agent.md § Offline printer): a job while the printer is offline fails at
    once, without touching the printer, and nothing prints late."""

    def test_job_fails_at_once_without_touching_the_printer(self):
        t = FakeTransport(probe=(False, "BlueTooth Printer not reachable (0xe00002d6)."))
        api = FakeApi(jobs=[fixture("kot_new.json")])
        agent, _ = make_agent(transport=t, api=api)
        agent.start()
        agent.tick()
        self.assertEqual([a[1] for a in api.acks], ["failed"])  # never "printing"
        error = api.acks[-1][2]
        self.assertTrue(error.startswith("Printer offline: BlueTooth Printer not reachable"), error)
        self.assertIn("Not printed", error)
        self.assertEqual(t.written, [])
        self.assertEqual(t.probes, 1)  # no extra connect attempt for the job
        self.assertEqual(agent.last_job["status"], "failed")

    def test_offline_reason_always_ends_a_sentence(self):
        self.assertEqual(
            offline_job_error("Network printer 10.0.0.9:9100 not reachable: timed out"),
            "Printer offline: Network printer 10.0.0.9:9100 not reachable: timed out. "
            "Not printed - reprint when the printer is on.",
        )
        self.assertIn("cannot reach the printer", offline_job_error(""))

    def test_printer_back_on_prints_the_next_job_not_the_failed_one(self):
        t = FakeTransport(probe=(False, "USB printer not found"))
        api = FakeApi(jobs=[fixture("kot_new.json")])
        agent, clock = make_agent(transport=t, api=api)
        agent.start()
        agent.tick()
        self.assertEqual(api.acks[-1][1], "failed")
        t.probe_result = (True, "USB 0x0456:0x0808")  # switched on
        api.jobs = [fixture("kot_addon.json")]
        clock.t += 2
        agent.tick()
        self.assertEqual(agent.printer_status, "online")
        self.assertEqual([a[1] for a in api.acks], ["failed", "printing", "printed"])
        self.assertEqual(len(t.written), 1)  # only the new job

    def test_unconfigured_printer_still_reports_its_own_reason(self):
        agent, _ = make_agent(transport=UnconfiguredTransport("No printer chosen in the app."),
                              api=FakeApi(jobs=[fixture("kot_new.json")]))
        agent.start()
        self.assertEqual(agent.printer_status, "unknown")
        agent.tick()
        self.assertEqual(agent.api.acks, [])  # an unconfigured app does not poll for jobs


class CadenceTests(unittest.TestCase):
    def test_printer_checked_every_printer_check_seconds(self):
        t = FakeTransport()
        agent, clock = make_agent(transport=t)
        agent.start()
        self.assertEqual(t.probes, 1)
        clock.t += 29
        agent.tick()
        self.assertEqual(t.probes, 1)
        clock.t += 2
        agent.tick()
        self.assertEqual(t.probes, 2)

    def test_printed_job_counts_as_a_check(self):
        t = FakeTransport()
        api = FakeApi()
        agent, clock = make_agent(transport=t, api=api)
        agent.start()
        clock.t += 25
        api.jobs = [fixture("kot_new.json")]
        agent.tick()
        clock.t += 10  # 35 s since the start probe, 10 s since the job
        agent.tick()
        self.assertEqual(t.probes, 1)

    def test_zero_disables_idle_checks(self):
        t = FakeTransport()
        agent, clock = make_agent(transport=t, printer_check_seconds=0)
        agent.start()
        clock.t += 3600
        agent.tick()
        self.assertEqual(t.probes, 1)  # only the start check

    def test_offline_printer_checked_every_2_s_then_back_to_30(self):
        t = FakeTransport(probe=(False, "USB printer not found"))
        agent, clock = make_agent(transport=t)
        agent.start()
        self.assertEqual((agent.printer_status, t.probes), ("offline", 1))
        clock.t += 1
        agent.tick()
        self.assertEqual(t.probes, 1)
        t.probe_result = (True, "USB 0x0456:0x0808")  # switched on
        clock.t += 1
        agent.tick()
        self.assertEqual((agent.printer_status, t.probes), ("online", 2))
        self.assertEqual(agent.api.heartbeats[-1]["printer_status"], "online")  # told at once
        clock.t += 29
        agent.tick()
        self.assertEqual(t.probes, 2)  # online again: every 30 s
        clock.t += 1
        agent.tick()
        self.assertEqual(t.probes, 3)

    def test_failed_job_marks_offline_and_rechecks_in_2_s(self):
        t = FakeTransport(write_error="USB write timed out")
        api = FakeApi(jobs=[fixture("kot_new.json")])
        agent, clock = make_agent(transport=t, api=api)
        agent.start()
        agent.tick()
        self.assertEqual((agent.printer_status, t.probes), ("offline", 1))
        clock.t += 2
        agent.tick()
        self.assertEqual(t.probes, 2)

    def test_zero_disables_checks_while_offline_too(self):
        t = FakeTransport(probe=(False, "USB printer not found"))
        agent, clock = make_agent(transport=t, printer_check_seconds=0)
        agent.start()
        clock.t += 60
        agent.tick()
        self.assertEqual(t.probes, 1)

    def test_heartbeat_every_heartbeat_seconds(self):
        agent, clock = make_agent()
        agent.start()
        n = len(agent.api.heartbeats)
        clock.t += 5
        agent.tick()
        self.assertEqual(len(agent.api.heartbeats), n)
        clock.t += 5
        agent.tick()
        self.assertEqual(len(agent.api.heartbeats), n + 1)


class PollSecondsTests(unittest.TestCase):
    def test_default_is_1_s_and_old_saved_2_means_1(self):
        from meelmate_print.config import config_from_raw

        self.assertEqual(config_from_raw({}).poll_seconds, 1)
        self.assertEqual(config_from_raw({"poll_seconds": 2}).poll_seconds, 1)  # app < 1.2.2
        self.assertEqual(config_from_raw({"poll_seconds": 0}).poll_seconds, 1)
        self.assertEqual(config_from_raw({"poll_seconds": 5}).poll_seconds, 5)
        self.assertEqual(config_from_raw({"poll_seconds": 0.5}).poll_seconds, 0.5)


class StatusFileTests(unittest.TestCase):
    def test_status_file_has_contract_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "status.json"
            agent, _ = make_agent(api=FakeApi(jobs=[fixture("kot_bar.json")]), status_file=path)
            agent.start()
            agent.tick()
            data = json.loads(path.read_text())
        for key in (
            "version", "pid", "updated_at", "state", "error", "api_ok", "api_error", "shop",
            "printer_status", "printer_name", "printer_error", "printer_checked_at", "last_job",
            "paper_mm", "cols", "paper_from",
        ):
            self.assertIn(key, data)
        self.assertEqual(data["state"], "running")
        self.assertEqual(data["shop"], SHOP)
        self.assertEqual(data["last_job"]["status"], "printed")

    def test_run_writes_stopped_on_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "status.json"
            agent, _ = make_agent(status_file=path)
            ticks = iter([False, False, True])
            agent.run(should_stop=lambda: next(ticks))
            self.assertEqual(json.loads(path.read_text())["state"], "stopped")
            self.assertFalse(agent.transport_open)


class JobLabelTests(unittest.TestCase):
    def test_labels(self):
        kot = fixture("kot_bar.json")
        self.assertTrue(job_label(kot).startswith("KOT"))
        self.assertIn(kot["payload"]["station_name"], job_label(kot))
        self.assertTrue(job_label(fixture("kot_addon.json")).startswith("ADD-ON KOT"))
        self.assertTrue(job_label(fixture("kot_cancel.json")).startswith("CANCEL KOT"))
        bill = fixture("bill_gst.json")
        self.assertEqual(job_label(bill), f"Bill {bill['payload']['invoice_number']}")
        self.assertEqual(job_label(fixture("drawer_cash.json")), "Cash drawer")
        self.assertTrue(job_label(fixture("z_report.json")).startswith("Z report"))
        self.assertTrue(job_label(fixture("credit_note.json")).startswith("Credit note"))
        self.assertTrue(job_label(fixture("kot_move.json")).startswith("Table move"))
        self.assertEqual(job_label({"kind": "kot", "payload": {}}), "KOT")


# --- transports: probe ---------------------------------------------------------


class FakeDevice:
    def __init__(self, *, paired=True, connected=False, can_connect=True, address="66-32-d8-85-fb-52",
                 name="BlueTooth Printer", major=0x06):
        self.paired, self.connected, self.can_connect = paired, connected, can_connect
        self.address, self._name, self.major = address, name, major
        self.closed_connection = False

    def name(self):
        return self._name

    def addressString(self):
        return self.address

    def deviceClassMajor(self):
        return self.major

    def isPaired(self):
        return self.paired

    def isConnected(self):
        return self.connected

    def openConnection(self):
        self.connected = self.can_connect
        return 0 if self.can_connect else -536870212

    def closeConnection(self):
        self.closed_connection = True
        self.connected = False
        return 0


class FakeBackend:
    def __init__(self, device=None, paired=None):
        self.dev, self._paired = device, paired or []

    def device(self, address):
        return self.dev

    def paired(self):
        return self._paired

    def pump(self, seconds):
        return None


def rfcomm(device) -> RfcommTransport:
    return RfcommTransport("66:32:D8:85:FB:52", probe_seconds=0.01, backend=FakeBackend(device))


class RfcommProbeTests(unittest.TestCase):
    def test_connected_link_is_online_and_left_alone(self):
        dev = FakeDevice(connected=True)
        self.assertEqual(rfcomm(dev).probe(), (True, "BlueTooth Printer"))
        self.assertFalse(dev.closed_connection)

    def test_link_opened_for_the_check_is_closed_again(self):
        dev = FakeDevice(connected=False)
        self.assertEqual(rfcomm(dev).probe(), (True, "BlueTooth Printer"))
        self.assertTrue(dev.closed_connection)

    def test_unreachable_printer_is_offline(self):
        ok, detail = rfcomm(FakeDevice(can_connect=False)).probe()
        self.assertFalse(ok)
        self.assertIn("not reachable", detail)

    def test_unpaired_printer_is_offline(self):
        ok, detail = rfcomm(FakeDevice(paired=False)).probe()
        self.assertFalse(ok)
        self.assertIn("not paired", detail)


class PairedDevicesTests(unittest.TestCase):
    def test_printers_first_addresses_in_colon_form(self):
        backend = FakeBackend(paired=[
            FakeDevice(name="AirPods", address="aa-bb-cc-dd-ee-ff", major=0x04),
            FakeDevice(name="BlueTooth Printer", connected=True),
            FakeDevice(name="Broken", address="nope"),
        ])
        out = paired_devices(backend)
        self.assertEqual([d["name"] for d in out], ["BlueTooth Printer", "AirPods"])
        self.assertEqual(out[0], {
            "address": "66:32:D8:85:FB:52", "name": "BlueTooth Printer",
            "connected": True, "is_printer": True,
        })
        self.assertFalse(out[1]["is_printer"])


class NetworkProbeTests(unittest.TestCase):
    def test_open_port_is_online_closed_port_is_offline(self):
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        try:
            self.assertEqual(NetworkTransport("127.0.0.1", port).probe(), (True, f"127.0.0.1:{port}"))
        finally:
            server.close()
        ok, detail = NetworkTransport("127.0.0.1", port, timeout=0.5).probe()
        self.assertFalse(ok)
        self.assertIn("not reachable", detail)


class CliTests(unittest.TestCase):
    def test_probe_cli_dry_run_exits_zero(self):
        from meelmate_print.__main__ import main

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text("token: t\ntransport: dry-run\n", encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
                main(["--config", str(path), "--probe"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn("printer online", out.getvalue())

    def test_probe_cli_no_printer_exits_one(self):
        from meelmate_print.__main__ import main

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text("token: t\ntransport: none\n", encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
                main(["--config", str(path), "--probe"])
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn("No printer chosen", out.getvalue())


if __name__ == "__main__":
    unittest.main()
