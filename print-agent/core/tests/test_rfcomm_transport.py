"""RFCOMM transport + bluetooth.method wiring — run from print-agent/macos:

    python -m unittest discover -s tests -v

IOBluetooth is replaced by a fake backend, so these run without pyobjc or a printer.
"""
from __future__ import annotations

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if sys.platform == "win32":  # Mac only (launchd, IOBluetooth, POSIX file modes)
    raise unittest.SkipTest("Mac app tests")

from meelmate_print.bluetooth_transport import (  # noqa: E402
    BluetoothTransport,
    BluetoothTransportError,
    bluetooth_from_config,
)
from meelmate_print.config import BluetoothConfig, load_config  # noqa: E402
from meelmate_print.rfcomm_transport import (  # noqa: E402
    RfcommTransport,
    RfcommTransportError,
    normalize_address,
)

ADDR = "66:32:D8:85:FB:52"
FAIL = -536870212  # kIOReturnError as IOBluetooth hands it to Python


class FakeRecord:
    def __init__(self, status=0, channel=2):
        self.status, self.channel = status, channel

    def getRFCOMMChannelID_(self, _out):
        return self.status, self.channel


class FakeChannel:
    def __init__(self, mtu=4, fail_at=None):
        self.mtu, self.fail_at = mtu, fail_at
        self.chunks: list[bytes] = []
        self.closed = False

    def getMTU(self):
        return self.mtu

    def writeSync_length_(self, data, length):
        assert len(data) == length
        if self.fail_at is not None and len(self.chunks) == self.fail_at:
            return FAIL
        self.chunks.append(bytes(data))
        return 0

    def closeChannel(self):
        self.closed = True
        return 0


class FakeDevice:
    def __init__(self, *, paired=True, connected=True, can_connect=True, records=None,
                 sdp_records=None, channel=None, open_status=0):
        self.paired, self.connected, self.can_connect = paired, connected, can_connect
        self.records = [FakeRecord()] if records is None else records
        self.sdp_records = sdp_records
        self.channel = channel or FakeChannel()
        self.open_status = open_status
        self.opened_on: list[int] = []
        self.sdp_queries = 0

    def name(self):
        return "BlueTooth Printer"

    def isPaired(self):
        return self.paired

    def isConnected(self):
        return self.connected

    def openConnection(self):
        self.connected = self.can_connect
        return 0 if self.can_connect else FAIL

    def services(self):
        return self.records

    def performSDPQuery_(self, _target):
        self.sdp_queries += 1
        if self.sdp_records is not None:
            self.records = self.sdp_records
        return 0

    def openRFCOMMChannelSync_withChannelID_delegate_(self, _out, chan_id, _delegate):
        self.opened_on.append(chan_id)
        if self.open_status != 0:
            return self.open_status, None
        return 0, self.channel


class FakeBackend:
    def __init__(self, device):
        self.dev = device
        self.addresses: list[str] = []

    def device(self, address):
        self.addresses.append(address)
        return self.dev

    def delegate(self):
        return object()

    def pump(self, seconds):
        return None


def transport(device, **kw) -> RfcommTransport:
    kw.setdefault("connect_seconds", 0.01)
    kw.setdefault("sdp_seconds", 0.01)
    return RfcommTransport(ADDR, drain_seconds=0, backend=FakeBackend(device), **kw)


def quiet(fn, *args):
    with redirect_stdout(io.StringIO()):
        return fn(*args)


class RfcommWriteTests(unittest.TestCase):
    def test_writes_esc_init_payload_in_mtu_chunks_then_closes(self):
        dev = FakeDevice(channel=FakeChannel(mtu=4))
        n = quiet(transport(dev).write, b"HELLO\n")
        self.assertEqual(n, 8)
        self.assertEqual(dev.channel.chunks, [b"\x1b\x40HE", b"LLO\n"])
        self.assertEqual(dev.opened_on, [2])
        self.assertTrue(dev.channel.closed)

    def test_does_not_double_the_init_command(self):
        dev = FakeDevice(channel=FakeChannel(mtu=512))
        quiet(transport(dev).write, b"\x1b\x40KOT")
        self.assertEqual(dev.channel.chunks, [b"\x1b\x40KOT"])

    def test_connects_when_link_is_down(self):
        dev = FakeDevice(connected=False)
        quiet(transport(dev).write, b"x")
        self.assertTrue(dev.connected)
        self.assertEqual(len(dev.channel.chunks), 1)

    def test_connect_failure_fails_the_job(self):
        dev = FakeDevice(connected=False, can_connect=False)
        with self.assertRaisesRegex(RfcommTransportError, "connect .* failed"):
            quiet(transport(dev).write, b"x")
        self.assertEqual(dev.opened_on, [])

    def test_unpaired_printer_is_an_error(self):
        with self.assertRaisesRegex(RfcommTransportError, "not paired"):
            quiet(transport(FakeDevice(paired=False)).open)

    def test_channel_open_failure_is_an_error(self):
        dev = FakeDevice(open_status=FAIL)
        with self.assertRaisesRegex(RfcommTransportError, "channel 2 open failed"):
            quiet(transport(dev).write, b"x")

    def test_write_failure_raises_and_still_closes_channel(self):
        dev = FakeDevice(channel=FakeChannel(mtu=2, fail_at=1))
        with self.assertRaisesRegex(RfcommTransportError, "write failed at byte 2/"):
            quiet(transport(dev).write, b"abcdef")
        self.assertTrue(dev.channel.closed)

    def test_configured_channel_skips_sdp(self):
        dev = FakeDevice(records=[])
        quiet(transport(dev, channel=5).write, b"x")
        self.assertEqual(dev.opened_on, [5])
        self.assertEqual(dev.sdp_queries, 0)

    def test_sdp_query_when_no_cached_records(self):
        dev = FakeDevice(records=[], sdp_records=[FakeRecord(status=FAIL), FakeRecord(channel=3)])
        quiet(transport(dev).write, b"x")
        self.assertEqual(dev.opened_on, [3])
        self.assertEqual(dev.sdp_queries, 1)

    def test_channel_is_looked_up_every_job(self):
        dev = FakeDevice(records=[FakeRecord(channel=2)])
        t = transport(dev)
        quiet(t.write, b"x")
        dev.records = [FakeRecord(channel=1)]  # printer moved its SPP channel
        quiet(t.write, b"y")
        self.assertEqual(dev.opened_on, [2, 1])

    def test_no_serial_service_is_an_error(self):
        dev = FakeDevice(records=[FakeRecord(status=FAIL)])
        with self.assertRaisesRegex(RfcommTransportError, "no serial"):
            quiet(transport(dev).write, b"x")

    def test_rfcomm_errors_are_bluetooth_errors(self):
        # Agent startup and AutoTransport catch BluetoothTransportError.
        self.assertTrue(issubclass(RfcommTransportError, BluetoothTransportError))


class AddressTests(unittest.TestCase):
    def test_normalizes_to_iobluetooth_form(self):
        self.assertEqual(normalize_address(ADDR), "66-32-d8-85-fb-52")
        self.assertEqual(normalize_address("66-32-d8-85-fb-52"), "66-32-d8-85-fb-52")

    def test_backend_gets_normalized_address(self):
        dev = FakeDevice()
        t = transport(dev)
        quiet(t.open)
        self.assertEqual(t.backend.addresses, ["66-32-d8-85-fb-52"])

    def test_bad_or_missing_address(self):
        for bad in ("", "66:32:D8:85:FB", "zz:32:D8:85:FB:52"):
            with self.subTest(bad=bad), self.assertRaises(RfcommTransportError):
                RfcommTransport(bad, backend=FakeBackend(FakeDevice()))


class MethodWiringTests(unittest.TestCase):
    def test_default_method_is_file(self):
        self.assertIsInstance(bluetooth_from_config(BluetoothConfig()), BluetoothTransport)

    def test_rfcomm_method(self):
        t = bluetooth_from_config(BluetoothConfig(method="rfcomm", address=ADDR, channel=2))
        self.assertIsInstance(t, RfcommTransport)
        self.assertEqual((t.address, t.channel), ("66-32-d8-85-fb-52", 2))

    def test_unknown_method(self):
        with self.assertRaisesRegex(BluetoothTransportError, "bluetooth.method"):
            bluetooth_from_config(BluetoothConfig(method="ble"))

    def test_yaml_method_and_channel(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text(
                "transport: bluetooth\n"
                f"bluetooth:\n  method: RFCOMM\n  address: \"{ADDR}\"\n  channel: 2\n",
                encoding="utf-8",
            )
            bc = load_config(path).bluetooth
            path.write_text("transport: bluetooth\n", encoding="utf-8")
            default = load_config(path).bluetooth
        self.assertEqual((bc.method, bc.channel, bc.address), ("rfcomm", 2, ADDR))
        self.assertEqual((default.method, default.channel), ("file", 0))


if __name__ == "__main__":
    unittest.main()
