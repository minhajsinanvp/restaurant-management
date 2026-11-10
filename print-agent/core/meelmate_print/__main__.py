from __future__ import annotations

import argparse
import json
import os
import signal
import sys
from pathlib import Path

from meelmate_print.agent import Agent, UnconfiguredTransport, status_paper
from meelmate_print.api import PrintApi
from meelmate_print.auto_transport import AutoTransport
from meelmate_print.bluetooth_transport import BluetoothTransportError, bluetooth_from_config
from meelmate_print.config import (
    AgentConfig,
    BluetoothConfig,
    ConfigError,
    NetworkConfig,
    UsbConfig,
    load_config,
    printer_agent_id,
    printer_entries,
    printer_key,
    printer_name,
    read_raw,
)
from meelmate_print.logship import LOG_FILE_ENV
from meelmate_print.network_transport import NetworkTransport
from meelmate_print.render import Doc, build_test_page, paper_cols, to_escpos
from meelmate_print.usb_transport import DryRunTransport, UsbTransport

TRANSPORT_CHOICES = (
    "auto",
    "cups",
    "windows",
    "usb",
    "bluetooth",
    "bt",
    "serial",
    "network",
    "wifi",
    "dry-run",
    "both",
)


def app_dir() -> Path:
    """Directory for config.yaml next to binary (frozen) or package root (dev)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundled_libusb_path() -> str:
    if getattr(sys, "frozen", False):
        meipass = Path(getattr(sys, "_MEIPASS", app_dir()))
        for candidate in (
            meipass / "libusb-1.0.dylib",
            app_dir() / "libusb-1.0.dylib",
        ):
            if candidate.exists():
                return str(candidate)
    homebrew = Path("/opt/homebrew/lib/libusb-1.0.dylib")
    if homebrew.exists():
        return str(homebrew)
    return ""


def default_config_path() -> Path:
    return app_dir() / "config.yaml"


def with_libusb(cfg: AgentConfig) -> AgentConfig:
    """Prefer config path; fall back to bundled / Homebrew libusb."""
    path = (cfg.usb.libusb_path or "").strip()
    if path and Path(path).exists():
        return cfg
    bundled = bundled_libusb_path()
    if bundled:
        cfg.usb.libusb_path = bundled
    return cfg


def apply_transport_override(cfg: AgentConfig, transport: str | None) -> AgentConfig:
    if transport:
        cfg.transport = transport.strip().lower()
    return cfg


def default_test_config(transport: str) -> AgentConfig:
    """Food Chow lab defaults when config.yaml is missing (test-page only)."""
    return AgentConfig(
        api_base="",
        tenant_slug="",
        token="",
        poll_seconds=2,
        heartbeat_seconds=10,
        agent_id="test",
        device_label="test",
        transport=transport,
        usb=UsbConfig(0x0456, 0x0808, bundled_libusb_path()),
        bluetooth=BluetoothConfig(),
        network=NetworkConfig(),
    )


def build_windows_transport(cfg: AgentConfig):
    """Windows twins of the Mac transports (1.1.0): USB through usbprint.sys (no driver
    swap), Bluetooth through its COM port, and Windows Settings printers. None = not one of
    those (network, dry-run … are the same everywhere)."""
    if cfg.transport == "windows":
        from meelmate_print.win_spooler_transport import WinSpoolerTransport, WinSpoolerTransportError

        try:
            return WinSpoolerTransport(cfg.windows.printer, timeout=cfg.windows.timeout, datatype=cfg.windows.datatype)
        except WinSpoolerTransportError as exc:
            raise SystemExit(str(exc)) from exc
    if cfg.transport == "usb" and sys.platform == "win32":
        from meelmate_print.win_usbprint_transport import UsbPrintTransport

        return UsbPrintTransport(cfg.usb.vendor_id, cfg.usb.product_id, write_timeout=cfg.usb.write_timeout)
    if cfg.transport in ("bluetooth", "bt", "serial") and sys.platform == "win32":
        from meelmate_print.win_bluetooth_transport import WinBluetoothError, WinBluetoothTransport

        try:
            return WinBluetoothTransport(
                cfg.bluetooth.address, method=cfg.bluetooth.method, channel=cfg.bluetooth.channel or 1
            )
        except WinBluetoothError as exc:
            raise SystemExit(str(exc)) from exc
    return None


def build_transport(cfg: AgentConfig):
    if cfg.transport in ("none", ""):
        return UnconfiguredTransport()
    if cfg.transport == "dry-run":
        return DryRunTransport()
    windows = build_windows_transport(cfg)
    if windows is not None:
        return windows
    if cfg.transport == "usb":
        return UsbTransport(cfg.usb)
    if cfg.transport in ("bluetooth", "bt", "serial"):
        try:
            return bluetooth_from_config(cfg.bluetooth)
        except BluetoothTransportError as exc:
            raise SystemExit(str(exc)) from exc
    if cfg.transport in ("network", "wifi"):
        net = cfg.network
        if not net.host:
            raise SystemExit("Set network.host in config.yaml (e.g. 192.168.1.50)")
        return NetworkTransport(net.host, net.port, net.timeout)
    if cfg.transport == "cups":
        from meelmate_print.cups_transport import CupsTransport, CupsTransportError

        try:
            return CupsTransport(cfg.cups.queue, timeout=cfg.cups.timeout)
        except CupsTransportError as exc:
            raise SystemExit(str(exc)) from exc
    if cfg.transport in ("auto", "both"):
        return AutoTransport(cfg)
    raise SystemExit(
        f"Unknown transport: {cfg.transport} "
        "(use auto|usb|bluetooth|network|dry-run)"
    )


def test_page_label(transport: str) -> str:
    if transport in ("bluetooth", "bt", "serial"):
        return "BT TEST OK"
    if transport in ("network", "wifi"):
        return "WIFI TEST OK"
    if transport == "dry-run":
        return "DRY-RUN TEST OK"
    if transport in ("auto", "both"):
        return "AUTO TEST OK"
    if transport == "cups":
        return "MAC PRINTER TEST OK"
    if transport == "windows":
        return "WINDOWS PRINTER TEST OK"
    return "USB TEST OK"


def test_page_doc(label: str, paper_mm: int, cols: int, name: str = "") -> Doc:
    return build_test_page(label, paper_mm, cols, name)


def read_config(config_path: Path, printer_id: str | None = None) -> AgentConfig:
    """One printer's config (``--printer`` picks it in a several-printer file); a clear
    one-line exit when the file or the printer is missing."""
    try:
        return load_config(config_path, printer_id)
    except ConfigError as exc:
        raise SystemExit(str(exc)) from exc


def list_printers(config_path: Path) -> list[dict]:
    """``--list-printers``: the printers in config.yaml (the apps and support read it)."""
    raw = read_raw(config_path)
    return [
        {
            "id": entry["id"],
            "name": printer_name(entry),
            "agent_id": printer_agent_id(raw, entry),
            "transport": str(entry.get("transport") or "none"),
            "key": printer_key(entry),
            "enabled": entry.get("enabled", True) is not False,
        }
        for entry in printer_entries(raw)
    ]


def run_loop(
    config_path: Path,
    transport_override: str | None = None,
    *,
    status_file: str | None = None,
    app: str = "cli",
    printer_id: str | None = None,
    log_file: str | None = None,
) -> None:
    cfg = apply_transport_override(
        with_libusb(read_config(config_path, printer_id)), transport_override
    )
    if not cfg.token or cfg.token.startswith("REPLACE"):
        raise SystemExit(
            "Set token in config.yaml (Superadmin → Printer → Create token)"
        )
    # tenant_slug optional — PrintAgent token identifies the shop
    try:
        transport = build_transport(cfg)
    except SystemExit as exc:
        # Bad printer settings: stay up and say why (heartbeat printer "unknown").
        transport = UnconfiguredTransport(str(exc.code))

    stopping = {"flag": False}

    def _stop(_signum, _frame):
        stopping["flag"] = True

    signal.signal(signal.SIGTERM, _stop)
    # Run by the Mac app: exit when the app goes away (crash / force quit), so a relaunched
    # app never finds an orphan agent still holding the printer.
    parent = os.getppid() if app != "cli" else None

    def should_stop() -> bool:
        return stopping["flag"] or (parent is not None and os.getppid() != parent)

    # 1.2.6: the app's supervisor names this printer's log file (log upload, restart marker).
    log_file = log_file or os.environ.get(LOG_FILE_ENV) or None
    agent = Agent(cfg, transport, status_file=status_file, app=app, log_file=log_file)
    try:
        agent.run(should_stop=should_stop)
    except KeyboardInterrupt:
        print("\nstopped")


def probe_once(
    config_path: Path, transport_override: str | None, printer_id: str | None = None
) -> int:
    cfg = apply_transport_override(
        with_libusb(read_config(config_path, printer_id)), transport_override
    )
    try:
        transport = build_transport(cfg)
    except SystemExit as exc:
        transport = UnconfiguredTransport(str(exc.code))
    try:
        transport.open()
        ok, detail = transport.probe()
    except Exception as exc:
        ok, detail = False, str(exc)
    finally:
        transport.close()
    print(f"printer {'online' if ok else 'offline'}: {detail}")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="MeelMate ESC/POS print agent")
    parser.add_argument(
        "-c",
        "--config",
        default=str(default_config_path()),
        help="Path to config.yaml",
    )
    parser.add_argument(
        "--transport",
        choices=TRANSPORT_CHOICES,
        default=None,
        help="Override config transport (e.g. bluetooth for BT test-page)",
    )
    parser.add_argument(
        "--printer",
        metavar="ID",
        default=None,
        help="Which printer of config.yaml's printers: list (--run / --test-page / --probe / "
        "--once). Not needed when the file has one printer",
    )
    parser.add_argument(
        "--list-printers",
        action="store_true",
        help="Print the printers in config.yaml as JSON then exit",
    )
    parser.add_argument(
        "--discover",
        metavar="KIND",
        choices=("usb", "bluetooth", "network", "system"),
        default=None,
        help="Find printers this computer can reach (usb | bluetooth | network | system) as JSON "
        "then exit (system = printers added in the computer's settings)",
    )
    parser.add_argument(
        "--virtual-printer",
        metavar="[HOST:]PORT",
        default=None,
        help="Run a pretend LAN printer that saves each slip as text (testing, no hardware)",
    )
    parser.add_argument(
        "--virtual-out",
        metavar="DIR",
        default="virtual-printer",
        help="Folder for --virtual-printer slips (default ./virtual-printer)",
    )
    parser.add_argument(
        "--run",
        action="store_true",
        help="Run the poll loop (the default when no other action is given)",
    )
    parser.add_argument(
        "--status-file",
        default=None,
        help="Write agent status JSON here every loop (the Mac app reads it). With "
        "--test-page / --preview: read the Superadmin paper the agent last used from it",
    )
    parser.add_argument(
        "--log-file",
        default=None,
        help="This printer's log file, for log upload to Superadmin (the app sets it via "
        "MEELMATE_PRINT_LOG_FILE)",
    )
    parser.add_argument(
        "--app-name",
        default="cli",
        help=argparse.SUPPRESS,  # "mac" when the menu-bar app runs the loop
    )
    parser.add_argument(
        "--probe",
        action="store_true",
        help="Check the printer once (online/offline + reason) then exit",
    )
    parser.add_argument(
        "--list-bluetooth",
        action="store_true",
        help="Print paired Bluetooth devices as JSON then exit (macOS)",
    )
    parser.add_argument(
        "--app",
        action="store_true",
        help="Start the app (macOS menu bar / Windows tray)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Process pending jobs once then exit",
    )
    parser.add_argument(
        "--test-page",
        action="store_true",
        help="Print local test page (no API) then exit",
    )
    parser.add_argument(
        "--preview",
        metavar="JSON",
        default=None,
        help="Print a plain-text preview of a job/payload JSON (no printer) then exit",
    )
    parser.add_argument(
        "--width",
        default=None,
        help="Paper for --preview / --test-page: 58 (32 cols) or 80 (48 cols); default = "
        "the Superadmin paper (--status-file), else config",
    )
    args = parser.parse_args(argv)
    config_path = Path(args.config)

    if args.app:
        if sys.platform == "win32":
            from meelmate_print.win_app import main as app_main
        else:
            from meelmate_print.mac_app import main as app_main

        app_main()
        return

    if args.virtual_printer:
        from meelmate_print.virtual_printer import run as run_virtual

        run_virtual(args.virtual_printer, args.virtual_out)
        return

    if args.discover:
        from meelmate_print.discovery import discover

        try:
            found = discover(args.discover, libusb_path=bundled_libusb_path())
        except Exception as exc:  # one clean line for the Printers window
            raise SystemExit(str(exc)) from exc
        print(json.dumps(found))
        return

    if args.list_printers:
        print(json.dumps(list_printers(config_path)))
        return

    if args.list_bluetooth:
        from meelmate_print.rfcomm_transport import paired_devices

        print(json.dumps(paired_devices()))
        return

    if args.probe:
        if not config_path.exists():
            raise SystemExit(f"Missing {config_path}")
        raise SystemExit(probe_once(config_path, args.transport, args.printer))

    if args.preview:
        from meelmate_print.preview import preview

        width, cols = args.width, None
        kot_layout = None
        cfg = None
        if config_path.exists():
            try:
                cfg = load_config(config_path, args.printer)
            except ConfigError:
                cfg = None  # several printers and none named: preview with default layout
        if cfg is not None:
            kot_layout = cfg.kot_layout
            if width is None:
                # Effective paper: Superadmin's (status.json of the running agent), else config.
                paper_mm, cols = status_paper(cfg, args.status_file)
                width = str(paper_mm)
        print(preview(args.preview, width=width or 58, kot_layout=kot_layout, cols=cols), end="")
        return

    if args.test_page:
        if config_path.exists():
            cfg = apply_transport_override(
                with_libusb(read_config(config_path, args.printer)), args.transport
            )
        else:
            transport = (args.transport or "usb").strip().lower()
            cfg = default_test_config(transport)
            print(f"no config.yaml — using Food Chow defaults (transport={transport})")
        label = test_page_label(cfg.transport)
        if args.width:
            cols = paper_cols(args.width)
            paper_mm = 80 if cols == 48 else 58
        else:
            paper_mm, cols = status_paper(cfg, args.status_file)
        print(f"test-page transport={cfg.transport} paper={paper_mm}mm/{cols}col")
        transport = build_transport(cfg)
        try:
            transport.open()
        except Exception as exc:  # any transport: one clean line for the Mac app dialog
            raise SystemExit(str(exc)) from exc
        try:
            data = to_escpos(
                test_page_doc(label, paper_mm, cols, cfg.name),
                cut=cfg.cut,
                feed_before_cut=cfg.feed_before_cut,
            )
            try:
                n = transport.write(data)
            except Exception as exc:
                raise SystemExit(f"Test page failed: {exc}") from exc
            print(f"test page sent ({n} bytes) label={label}")
        finally:
            transport.close()
        return

    if not config_path.exists():
        raise SystemExit(
            f"Missing {config_path}. Copy config.example.yaml → config.yaml"
        )

    if args.once:
        cfg = apply_transport_override(
            with_libusb(read_config(config_path, args.printer)), args.transport
        )
        transport = build_transport(cfg)
        print(f"once transport={cfg.transport}")
        agent = Agent(cfg, transport, api=PrintApi(cfg))
        try:
            jobs = agent.api.list_pending(limit=20)
            if not jobs:
                print("no pending jobs")
                return
            for job in jobs:
                agent.process(job)
        finally:
            transport.close()
        return

    run_loop(
        config_path,
        transport_override=args.transport,
        status_file=args.status_file,
        app=args.app_name,
        printer_id=args.printer,
        log_file=args.log_file,
    )


if __name__ == "__main__":
    main(sys.argv[1:])
