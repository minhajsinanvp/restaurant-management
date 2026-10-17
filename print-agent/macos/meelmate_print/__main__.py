from __future__ import annotations

import argparse
import json
import os
import signal
import sys
from pathlib import Path

from meelmate_print.agent import Agent, UnconfiguredTransport
from meelmate_print.api import PrintApi
from meelmate_print.auto_transport import AutoTransport
from meelmate_print.bluetooth_transport import BluetoothTransportError, bluetooth_from_config
from meelmate_print.config import (
    AgentConfig,
    BluetoothConfig,
    NetworkConfig,
    UsbConfig,
    load_config,
)
from meelmate_print.network_transport import NetworkTransport
from meelmate_print.usb_transport import DryRunTransport, UsbTransport

TRANSPORT_CHOICES = (
    "auto",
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


def build_transport(cfg: AgentConfig):
    if cfg.transport in ("none", ""):
        return UnconfiguredTransport()
    if cfg.transport == "dry-run":
        return DryRunTransport()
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
    return "USB TEST OK"


def run_loop(
    config_path: Path,
    transport_override: str | None = None,
    *,
    status_file: str | None = None,
    app: str = "cli",
) -> None:
    cfg = apply_transport_override(with_libusb(load_config(config_path)), transport_override)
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

    agent = Agent(cfg, transport, status_file=status_file, app=app)
    try:
        agent.run(should_stop=should_stop)
    except KeyboardInterrupt:
        print("\nstopped")


def probe_once(config_path: Path, transport_override: str | None) -> int:
    cfg = apply_transport_override(with_libusb(load_config(config_path)), transport_override)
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
        "--run",
        action="store_true",
        help="Run the poll loop (the default when no other action is given)",
    )
    parser.add_argument(
        "--status-file",
        default=None,
        help="Write agent status JSON here every loop (the Mac app reads it)",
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
        help="Start the macOS menu-bar app",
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
        help="Paper for --preview: 58 (32 cols) or 80 (48 cols); default from config",
    )
    args = parser.parse_args(argv)
    config_path = Path(args.config)

    if args.app:
        from meelmate_print.mac_app import main as app_main

        app_main()
        return

    if args.list_bluetooth:
        from meelmate_print.rfcomm_transport import paired_devices

        sys.stdout.write(json.dumps(paired_devices()) + "\n")
        return

    if args.probe:
        if not config_path.exists():
            raise SystemExit(f"Missing {config_path}")
        raise SystemExit(probe_once(config_path, args.transport))

    if args.preview:
        from meelmate_print.preview import preview

        width = args.width
        kot_layout = None
        if config_path.exists():
            cfg = load_config(config_path)
            kot_layout = cfg.kot_layout
            if width is None:
                width = str(cfg.paper_mm)
        sys.stdout.write(preview(args.preview, width=width or 58, kot_layout=kot_layout))
        return

    if args.test_page:
        if config_path.exists():
            cfg = apply_transport_override(
                with_libusb(load_config(config_path)), args.transport
            )
        else:
            transport = (args.transport or "usb").strip().lower()
            cfg = default_test_config(transport)
            print(f"no config.yaml — using Food Chow defaults (transport={transport})")
        label = test_page_label(cfg.transport)
        print(f"test-page transport={cfg.transport}")
        transport = build_transport(cfg)
        try:
            transport.open()
        except Exception as exc:  # any transport: one clean line for the Mac app dialog
            raise SystemExit(str(exc)) from exc
        try:
            data = (
                b"\x1b\x40"
                b"\x1d\x21\x11"
                b"MEELMATE\n"
                b"\x1d\x21\x00"
                b"\x1b\x61\x01"
                + label.encode("ascii")
                + b"\n"
                + b"\x1b\x61\x00"
                + b"print-agent --test-page\n"
                + b"\n\n\n\n"
                + b"\x1d\x56\x00"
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
            with_libusb(load_config(config_path)), args.transport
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
    )


if __name__ == "__main__":
    main(sys.argv[1:])
