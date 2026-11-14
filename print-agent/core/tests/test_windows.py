"""Windows app (1.1.0, print-agent.md § Windows app) with fake Win32: spooler, usbprint, Bluetooth
COM ports, registry, processes. Runs on any OS (the real Windows check is GitHub Actions and the
shop PC).

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from meelmate_print import config as c  # noqa: E402
from meelmate_print import win_support as ws  # noqa: E402
from meelmate_print.__main__ import build_transport  # noqa: E402
from meelmate_print.app_api import connection_label  # noqa: E402
from meelmate_print.win_bluetooth_transport import (  # noqa: E402
    WinBluetoothError,
    WinBluetoothTransport,
    bluetooth_ports,
    device_name,
    list_devices as bt_devices,
    norm_address,
)
from meelmate_print.win_spooler_transport import (  # noqa: E402
    JOB_STATUS_PAPEROUT,
    PRINTER_STATUS_OFFLINE,
    WinSpoolerTransport,
    WinSpoolerTransportError,
    list_printers,
    printer_state,
)
from meelmate_print.win_usbprint_transport import (  # noqa: E402
    ERROR_IO_PENDING,
    IOCTL_USBPRINT_GET_LPT_STATUS,
    WAIT_OBJECT_0,
    WAIT_TIMEOUT,
    UsbPrintError,
    UsbPrintTimeout,
    UsbPrintTransport,
    _Win32,
    list_devices as usb_devices,
    lpt_warning,
    parse_1284_id,
    parse_lpt_status,
    path_ids,
)


class FakeSpooler:
    """win32print with one printer. ``job_polls``: GetJob answers before the job is gone;
    ``job_status``: Status bits it reports meanwhile."""

    def __init__(self, *, status=0, attributes=0, job_polls=2, job_status=0, refuse=()):
        self.status, self.attributes = status, attributes
        self.job_polls, self.job_status = job_polls, job_status
        self.refuse = set(refuse)
        self.calls: list[tuple] = []
        self.data = b""

    def OpenPrinter(self, name):
        if name != "XP-80C":
            raise OSError("not found")
        return "h"

    def ClosePrinter(self, h):
        self.calls.append(("close",))

    def GetPrinter(self, h, level):
        return {"Status": self.status, "Attributes": self.attributes}

    def StartDocPrinter(self, h, level, info):
        self.calls.append(("start", info[2]))
        if info[2] in self.refuse:
            raise OSError("datatype refused")
        return 7

    def StartPagePrinter(self, h):
        pass

    def WritePrinter(self, h, data):
        self.data = data
        return len(data)

    def EndPagePrinter(self, h):
        pass

    def EndDocPrinter(self, h):
        self.calls.append(("end",))

    def GetJob(self, h, job, level):
        if self.job_polls <= 0:
            raise OSError("job gone")
        self.job_polls -= 1
        return {"Status": self.job_status}

    def SetJob(self, h, job, level, info, command):
        self.calls.append(("delete", job, command))

    def EnumPrinters(self, flags, name, level):
        return [
            {"pPrinterName": "XP-80C", "pDriverName": "Generic / Text Only", "pPortName": "USB001"},
            {"pPrinterName": "HP LaserJet", "pDriverName": "HP Universal", "pPortName": "IP_10.0.0.9"},
            {"pPrinterName": "Microsoft Print to PDF", "pDriverName": "Microsoft Print To PDF", "pPortName": "PORTPROMPT:"},
        ]


def spooler(fake, timeout=20.0):
    clock = SimpleNamespace(t=0.0)

    def sleep(s):
        clock.t += s

    return WinSpoolerTransport("XP-80C", timeout=timeout, wp=fake, sleep=sleep, clock=lambda: clock.t), clock


class SpoolerTests(unittest.TestCase):
    def test_raw_job_waits_until_it_leaves_the_queue(self):
        fake = FakeSpooler(job_polls=3)
        t, clock = spooler(fake)
        self.assertEqual(t.write(b"\x1b@hi"), 4)
        self.assertEqual(fake.data, b"\x1b@hi")
        self.assertIn(("start", "RAW"), fake.calls)
        self.assertEqual(clock.t, 1.5)
        self.assertNotIn("delete", [x[0] for x in fake.calls])

    def test_v4_driver_gets_xps_pass(self):
        fake = FakeSpooler(refuse={"RAW"}, job_polls=0)
        t, _ = spooler(fake)
        t.write(b"x")
        self.assertEqual([x[1] for x in fake.calls if x[0] == "start"], ["RAW", "XPS_PASS"])
        self.assertEqual(t.datatype, "XPS_PASS")

    def test_paper_out_deletes_the_job(self):
        fake = FakeSpooler(job_polls=99, job_status=JOB_STATUS_PAPEROUT)
        t, _ = spooler(fake)
        with self.assertRaisesRegex(WinSpoolerTransportError, "out of paper.*cancelled"):
            t.write(b"x")
        self.assertIn(("delete", 7, 5), fake.calls)

    def test_off_printer_times_out_and_deletes(self):
        fake = FakeSpooler(job_polls=999)
        t, _ = spooler(fake, timeout=4)
        with self.assertRaisesRegex(WinSpoolerTransportError, "did not print within 4 s"):
            t.write(b"x")
        self.assertIn(("delete", 7, 5), fake.calls)

    def test_printer_state(self):
        self.assertEqual(printer_state("XP-80C", FakeSpooler()), (True, "Windows printer XP-80C"))
        self.assertIn("off or not connected", printer_state("XP-80C", FakeSpooler(status=PRINTER_STATUS_OFFLINE))[1])
        self.assertIn("Use printer offline", printer_state("XP-80C", FakeSpooler(attributes=0x400))[1])
        self.assertIn("not found", printer_state("Gone", FakeSpooler())[1])
        t, _ = spooler(FakeSpooler(status=PRINTER_STATUS_OFFLINE))
        with self.assertRaises(WinSpoolerTransportError):
            t.open()

    def test_list_printers_skips_pdf_and_puts_receipt_first(self):
        rows = list_printers(FakeSpooler())
        self.assertEqual([r["label"] for r in rows], ["XP-80C", "HP LaserJet"])
        self.assertTrue(rows[0]["likely"])
        self.assertFalse(rows[1]["likely"])
        self.assertEqual(rows[0]["choice"], {"transport": "windows", "windows": {"printer": "XP-80C", "timeout": 20.0}})
        self.assertEqual(rows[0]["key"], "win:XP-80C")


PATH = r"\\?\usb#vid_0456&pid_0808#5&1a2b3c&0&1#{28d78fad-5a12-11d1-ae5b-0000f803a8c2}"


class FakeUsb:
    def __init__(self, paths=(PATH,), device_id=b"\x00\x2aMFG:Xprinter;CMD:ESC/POS;MDL:XP-80C;", lpt=None):
        self.paths = list(paths)
        self.id = device_id
        self.lpt = lpt
        self.written: list[bytes] = []
        self.timeouts: list[float] = []
        self.opened = self.closed = 0

    def device_paths(self):
        return self.paths

    def open(self, path):
        self.opened += 1
        return "h"

    def write(self, handle, data, timeout=None):
        self.written.append(data)
        self.timeouts.append(timeout)
        return len(data)

    def device_id(self, handle):
        return self.id

    def lpt_status(self, handle, timeout=None):
        if isinstance(self.lpt, Exception):
            raise self.lpt
        return self.lpt

    def close(self, handle):
        self.closed += 1


class FakeKernel32:
    """kernel32 for ``_Win32`` (1.2.6 overlapped I/O). ``hang=True``: WriteFile goes pending and
    never completes until CancelIoEx; WaitForSingleObject really sleeps its timeout."""

    def __init__(self, *, hang=False, status=None):
        self.hang = hang
        self.status = status  # LPT status byte, None = IOCTL fails
        self.calls: list[str] = []
        self.waits: list[int] = []
        self.cancelled = False
        self.last_error = 0
        self.pending_bytes = 0
        self.events = 0
        self.closed: list = []

    def CreateFileW(self, path, access, share, sa, disposition, flags, template):
        self.calls.append("CreateFileW")
        self.open_flags = flags
        return 77

    def CreateEventW(self, sa, manual, initial, name):
        self.events += 1
        return 1000 + self.events

    def WriteFile(self, handle, buf, size, written, ov):
        self.calls.append("WriteFile")
        if self.hang:
            self.last_error = ERROR_IO_PENDING
            return 0
        self.pending_bytes = size
        return 1

    def DeviceIoControl(self, handle, code, inbuf, insize, outbuf, outsize, got, ov):
        self.calls.append(f"DeviceIoControl:{code:#x}")
        if self.hang:
            self.last_error = ERROR_IO_PENDING
            return 0
        if self.status is None or code != IOCTL_USBPRINT_GET_LPT_STATUS:
            self.last_error = 1  # ERROR_INVALID_FUNCTION
            return 0
        outbuf[0] = bytes([self.status])
        self.pending_bytes = 1
        return 1

    def WaitForSingleObject(self, event, ms):
        self.waits.append(ms)
        if self.hang and not self.cancelled:
            time.sleep(ms / 1000)
            return WAIT_TIMEOUT
        return WAIT_OBJECT_0

    def CancelIoEx(self, handle, ov):
        self.calls.append("CancelIoEx")
        self.cancelled = True
        return 1

    def GetOverlappedResult(self, handle, ov, done, wait):
        if self.cancelled:
            self.last_error = 995  # ERROR_OPERATION_ABORTED
            return 0
        done._obj.value = self.pending_bytes
        return 1

    def CloseHandle(self, handle):
        self.closed.append(handle)
        return 1


def fake_win(kernel):
    return _Win32(kernel32=kernel, setupapi=object(), get_last_error=lambda: kernel.last_error)


class UsbTimeLimitTests(unittest.TestCase):
    """1.2.6: a printer that stops taking data can't freeze the agent (mazak, 9 Nov)."""

    def transport(self, kernel, timeout=0.05):
        win = fake_win(kernel)
        win.device_paths = lambda: [PATH]
        return UsbPrintTransport(0x0456, 0x0808, win=win, write_timeout=timeout)

    def test_stuck_write_is_cancelled_within_the_time_limit(self):
        kernel = FakeKernel32(hang=True)
        t = self.transport(kernel)
        began = time.monotonic()
        with self.assertRaises(UsbPrintTimeout) as caught:
            t.write(b"x" * 10)
        self.assertLess(time.monotonic() - began, 1.0)
        self.assertIn("CancelIoEx", kernel.calls)
        self.assertEqual(kernel.calls.count("WriteFile"), 1)  # never resent
        self.assertEqual(kernel.waits[0], 50)
        self.assertIn(77, kernel.closed)  # the printer handle is closed
        self.assertTrue(str(caught.exception).startswith("Printer not responding for 0.05 s."))
        self.assertIsInstance(caught.exception, UsbPrintError)  # agent: job failed, printer offline

    def test_default_message(self):
        self.assertEqual(
            UsbPrintTimeout.__mro__[1], UsbPrintError,
        )
        from meelmate_print.win_usbprint_transport import timeout_message

        self.assertEqual(timeout_message(10.0),
                         "Printer not responding for 10 s. Check paper and cover, then reprint.")

    def test_good_write_and_overlapped_open(self):
        kernel = FakeKernel32()
        t = self.transport(kernel)
        self.assertEqual(t.write(b"0123456789"), 10)
        self.assertNotIn("CancelIoEx", kernel.calls)
        self.assertTrue(kernel.open_flags & 0x40000000)  # FILE_FLAG_OVERLAPPED

    def test_probe_reads_lpt_status_as_a_warning_only(self):
        t = self.transport(FakeKernel32(status=0x10 | 0x08 | 0x20))  # selected, no error, paper empty
        self.assertEqual(t.probe(), (True, "USB 0456:0808"))  # still online
        self.assertEqual(t.warning, "Paper out?")
        t = self.transport(FakeKernel32(status=0x18))
        self.assertEqual(t.probe()[0], True)
        self.assertEqual(t.warning, "")
        t = self.transport(FakeKernel32(status=None))  # IOCTL not supported: silent
        self.assertEqual(t.probe(), (True, "USB 0456:0808"))
        self.assertEqual(t.warning, "")
        kernel = FakeKernel32(hang=True)
        t = self.transport(kernel, timeout=0.02)  # status call hangs: cancelled, silent
        self.assertTrue(t.probe()[0])
        self.assertEqual(t.warning, "")
        self.assertIn("CancelIoEx", kernel.calls)

    def test_lpt_status_bits(self):
        self.assertEqual(parse_lpt_status(0x38), {"paper_empty": True, "selected": True, "error": False})
        self.assertEqual(parse_lpt_status(0x10), {"paper_empty": False, "selected": True, "error": True})
        self.assertEqual(lpt_warning(0x38), "Paper out?")
        self.assertEqual(lpt_warning(0x18), "")
        self.assertEqual(lpt_warning(0x10), "Printer reports an error (cover open?)")
        self.assertEqual(lpt_warning(0x00), "")  # all zero = not implemented
        self.assertEqual(lpt_warning(None), "")

    def test_probe_ignores_a_failing_status_call(self):
        fake = FakeUsb(lpt=OSError("busy"))
        t = UsbPrintTransport(0x0456, 0x0808, win=fake)
        self.assertEqual(t.probe(), (True, "USB 0456:0808"))
        self.assertEqual(t.warning, "")

    def test_write_timeout_config(self):
        self.assertEqual(c._write_timeout(None), 10.0)
        self.assertEqual(c._write_timeout("15"), 15.0)
        self.assertEqual(c._write_timeout(0), 10.0)
        self.assertEqual(c._write_timeout(0.2), 1.0)
        self.assertEqual(c._write_timeout(999), 120.0)
        cfg = c.config_from_raw({"usb": {"vendor_id": "0x4b43", "product_id": "0x3830", "write_timeout": 6}})
        self.assertEqual(cfg.usb.write_timeout, 6.0)
        self.assertEqual(c.config_from_raw({}).usb.write_timeout, 10.0)


class KeepAwakeTests(unittest.TestCase):
    def test_keep_awake(self):
        calls = []
        k = SimpleNamespace(SetThreadExecutionState=lambda flags: calls.append(flags) or 0x80000000)
        self.assertTrue(ws.keep_awake(k))
        self.assertEqual(calls, [0x80000001])  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        if sys.platform != "win32":
            self.assertFalse(ws.keep_awake())  # Mac / Linux: nothing to do, no error


class UsbPrintTests(unittest.TestCase):
    def test_ids_and_1284(self):
        self.assertEqual(path_ids(PATH), (0x0456, 0x0808))
        self.assertIsNone(path_ids("\\\\?\\hid#vid_x"))
        fields = parse_1284_id(b"\x00\x2aMFG:Xprinter;CMD:ESC/POS;MDL:XP-80C;")
        self.assertEqual((fields["MFG"], fields["MDL"], fields["CMD"]), ("Xprinter", "XP-80C", "ESC/POS"))
        self.assertEqual(parse_1284_id(b"\x00\x20MANUFACTURER:Epson;MODEL:TM-T82;")["MDL"], "TM-T82")

    def test_write_in_chunks_to_the_matching_device(self):
        fake = FakeUsb()
        t = UsbPrintTransport(0x0456, 0x0808, chunk=4, win=fake)
        self.assertEqual(t.write(b"0123456789"), 10)
        self.assertEqual(fake.written, [b"0123", b"4567", b"89"])
        self.assertEqual(fake.timeouts, [10.0, 10.0, 10.0])  # 1.2.6: each chunk has a time limit
        self.assertEqual((fake.opened, fake.closed), (1, 1))
        self.assertEqual(t.probe(), (True, "USB 0456:0808"))
        self.assertEqual(t.warning, "")  # no LPT status: nothing to say

    def test_missing_printer(self):
        t = UsbPrintTransport(0x0416, 0x5011, win=FakeUsb())
        ok, detail = t.probe()
        self.assertFalse(ok)
        self.assertIn("0416:5011 not found", detail)
        with self.assertRaises(UsbPrintError):
            t.write(b"x")

    def test_list_devices_names_from_1284(self):
        [row] = usb_devices(FakeUsb(paths=[PATH, PATH.replace("5&1a", "6&9z")]))  # same model twice: once
        self.assertEqual(row["label"], "Xprinter XP-80C")
        self.assertEqual(row["detail"], "USB · 0456:0808 · ESC/POS")
        self.assertEqual(row["choice"], {"transport": "usb", "usb": {"vendor_id": 0x0456, "product_id": 0x0808}})


def port(device, hwid):
    return SimpleNamespace(device=device, hwid=hwid)


PORTS = [
    port("COM3", r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_LOCALMFG&0000\7&1&0&000000000000_00000000"),
    port("COM4", r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_LOCALMFG&0002\7&2F0A&0&6632D885FB52_C00000000"),
    port("COM1", r"ACPI\PNP0501\1"),
]


class FakeSerial:
    def __init__(self, port, **kw):
        self.port, self.kw = port, kw
        self.data = b""
        self.closed = False

    def write(self, data):
        self.data += data
        return len(data)

    def flush(self):
        pass

    def close(self):
        self.closed = True


class FakeReg:
    HKEY_LOCAL_MACHINE = HKEY_CURRENT_USER = "hk"
    REG_SZ = 1

    def __init__(self, values=None):
        self.values = dict(values or {})

    def OpenKey(self, root, path):
        if not any(k[0] == path for k in self.values):
            raise OSError("no key")
        return self._key(path)

    def CreateKey(self, root, path):
        return self._key(path)

    def _key(self, path):
        class Key:
            def __enter__(self):
                return path

            def __exit__(self, *a):
                return False

        return Key()

    def QueryValueEx(self, key, name):
        if (key, name) not in self.values:
            raise OSError("no value")
        return self.values[(key, name)], 1

    def SetValueEx(self, key, name, _reserved, _type, value):
        self.values[(key, name)] = value

    def DeleteValue(self, key, name):
        if (key, name) not in self.values:
            raise OSError("no value")
        del self.values[(key, name)]


class BluetoothTests(unittest.TestCase):
    def test_outgoing_ports_only(self):
        self.assertEqual(bluetooth_ports(PORTS), [{"port": "COM4", "address": "66:32:D8:85:FB:52"}])
        self.assertEqual(norm_address("66-32-d8-85-fb-52"), "66:32:D8:85:FB:52")
        with self.assertRaises(WinBluetoothError):
            norm_address("nope")

    def test_write_through_the_com_port_found_by_address(self):
        opened = []

        def open_serial(p, **kw):
            dev = FakeSerial(p, **kw)
            opened.append(dev)
            return dev

        t = WinBluetoothTransport("66-32-D8-85-FB-52", method="rfcomm", chunk=64, ports=lambda: PORTS,
                                  open_serial=open_serial, sleep=lambda s: None)
        self.assertEqual(t.method, "com")  # a Mac config prints through the COM port
        self.assertEqual(t.write(b"x" * 150), 150)
        self.assertEqual((opened[0].port, opened[0].data, opened[0].closed), ("COM4", b"x" * 150, True))
        self.assertEqual(t.probe(), (True, "Bluetooth 66:32:D8:85:FB:52 (COM4)"))

    def test_not_paired(self):
        t = WinBluetoothTransport("AA:BB:CC:DD:EE:FF", ports=lambda: PORTS, sleep=lambda s: None)
        ok, detail = t.probe()
        self.assertFalse(ok)
        self.assertIn("no COM port", detail)
        with self.assertRaisesRegex(WinBluetoothError, "Pair it"):
            t.write(b"x")

    def test_names_from_the_registry(self):
        key = r"SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices\6632d885fb52"
        reg = FakeReg({(key, "Name"): b"BlueTooth Printer\x00junk"})
        self.assertEqual(device_name("66:32:D8:85:FB:52", reg), "BlueTooth Printer")
        [row] = bt_devices(PORTS, reg)
        self.assertEqual((row["label"], row["key"], row["detail"]),
                         ("BlueTooth Printer", "bt:66:32:D8:85:FB:52", "Bluetooth · 66:32:D8:85:FB:52 · COM4"))
        self.assertTrue(row["likely"])
        self.assertEqual(row["choice"]["bluetooth"], {"method": "com", "address": "66:32:D8:85:FB:52"})


class SupportTests(unittest.TestCase):
    def test_start_with_windows(self):
        reg = FakeReg()
        exe = r"C:\Users\shop\AppData\Local\Programs\MeelMate Print\MeelMatePrint.exe"
        self.assertFalse(ws.login_item_enabled(exe, reg))
        ws.set_login_item(True, exe, reg)
        self.assertEqual(reg.values[(ws.RUN_KEY, ws.APP_NAME)], f'"{exe}"')
        self.assertTrue(ws.login_item_enabled(exe, reg))
        self.assertFalse(ws.login_item_enabled(r"C:\other\MeelMatePrint.exe", reg))
        ws.set_login_item(False, exe, reg)
        self.assertFalse(ws.login_item_enabled(exe, reg))
        ws.set_login_item(False, exe, reg)  # already off: no error

    def test_children_start_hidden_and_in_the_job(self):
        started, assigned = [], []
        job = SimpleNamespace(assign=lambda proc: assigned.append(proc))
        start = ws.popen_factory(job, popen=lambda cmd, **kw: started.append((cmd, kw)) or "proc")
        self.assertEqual(start(["MeelMatePrint.exe", "--run"], cwd="x"), "proc")
        self.assertEqual(started[0][1]["creationflags"], ws.CREATE_NO_WINDOW)
        self.assertEqual(assigned, ["proc"])

    def test_single_instance(self):
        first = SimpleNamespace(CreateMutexW=lambda *a: 42, GetLastError=lambda: 0)
        second = SimpleNamespace(CreateMutexW=lambda *a: 43, GetLastError=lambda: ws.ERROR_ALREADY_EXISTS)
        self.assertEqual(ws.single_instance(first), 42)
        self.assertIsNone(ws.single_instance(second))

    def test_old_scheduled_task_is_removed(self):
        calls = []

        def run(args, **kw):
            calls.append(args[:2])
            return SimpleNamespace(returncode=0 if args[1] == "/Query" else 0)

        self.assertTrue(ws.remove_legacy_task(run))
        self.assertEqual(calls, [["schtasks", "/Query"], ["schtasks", "/Delete"], ["taskkill", "/IM"]])
        self.assertFalse(ws.remove_legacy_task(lambda args, **kw: SimpleNamespace(returncode=1)))

    def test_paths_follow_test_home(self):
        with mock.patch.dict("os.environ", {"MEELMATE_PRINT_HOME": "/tmp/mm-win"}):
            self.assertEqual(ws.config_path(), Path("/tmp/mm-win/config.yaml"))
            self.assertEqual(ws.log_path(), Path("/tmp/mm-win/logs/print-agent.log"))
        with mock.patch.dict("os.environ", {"MEELMATE_PRINT_HOME": "", "LOCALAPPDATA": r"C:\Users\shop\AppData\Local"}):
            self.assertEqual(ws.support_dir().name, "MeelMate Print")
        self.assertTrue(ws.page_path().is_file())


class ChoosingTransportTests(unittest.TestCase):
    def test_on_windows(self):
        with mock.patch.object(sys, "platform", "win32"):
            usb = build_transport(c.config_from_raw({"transport": "usb", "usb": {"vendor_id": 0x456, "product_id": 0x808}}))
            self.assertIsInstance(usb, UsbPrintTransport)
            bt = build_transport(c.config_from_raw({"transport": "bluetooth", "bluetooth": {"method": "rfcomm", "address": "66:32:D8:85:FB:52"}}))
            self.assertIsInstance(bt, WinBluetoothTransport)
            win = build_transport(c.config_from_raw({"transport": "windows", "windows": {"printer": "XP-80C"}}))
            self.assertIsInstance(win, WinSpoolerTransport)
            with self.assertRaises(SystemExit):
                build_transport(c.config_from_raw({"transport": "windows"}))

    def test_windows_printer_entry(self):
        entry = {"transport": "windows", "windows": {"printer": "XP-80C"}}
        self.assertEqual(c.printer_key(entry), "win:XP-80C")
        self.assertEqual(c.default_printer_name(entry), "Windows printer")
        self.assertEqual(connection_label(entry), "Windows printer · XP-80C")
        cfg = c.config_from_raw({"transport": "windows", "windows": {"printer": "XP-80C", "datatype": "xps_pass"}})
        self.assertEqual((cfg.windows.printer, cfg.windows.datatype), ("XP-80C", "XPS_PASS"))


class TrayTests(unittest.TestCase):
    def test_menu_actions_take_icon_and_item(self):
        try:
            import pystray  # noqa: F401
            from meelmate_print import win_app
        except Exception as exc:  # pystray / Pillow missing on this machine
            self.skipTest(f"tray libraries: {exc}")
        action = win_app._cb(lambda *a: a, "x")
        self.assertEqual(action.__code__.co_argcount, 2)
        app = win_app.WinApp.__new__(win_app.WinApp)
        app.summary = {
            "connection": "Connected · Nut.Mug", "tone": "offline", "warning": "",
            "printers": [{"id": "counter", "enabled": True, "tone": "offline", "title": "Counter printer — Bills",
                          "status": "Printer is off · USB · 0456:0808", "detail": "", "last": ""}],
        }
        app.pending_tests = {}
        app.executable = "x.exe"
        texts = [str(getattr(i, "text", "")) for i in app.menu_items()]
        self.assertIn("⚠  Counter printer — Bills", texts)
        self.assertIn("Printers…", texts)
        self.assertEqual(win_app.tray_image("online").size, (64, 64))


if __name__ == "__main__":
    unittest.main()
