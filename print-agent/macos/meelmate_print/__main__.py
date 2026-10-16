from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from meelmate_print.api import PrintApi, PrintApiError
from meelmate_print.auto_transport import AutoTransport, AutoTransportError
from meelmate_print.bluetooth_transport import BluetoothTransport, BluetoothTransportError
from meelmate_print.config import (
    AGENT_VERSION,
    AgentConfig,
    BluetoothConfig,
    NetworkConfig,
    UsbConfig,
    load_config,
)
from meelmate_print.network_transport import NetworkTransport, NetworkTransportError
from meelmate_print.render import render_job
from meelmate_print.usb_transport import DryRunTransport, UsbTransport, UsbTransportError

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


def detect_os_name() -> str:
    import platform

    return platform.system().lower() or "unknown"


def send_heartbeat(api: PrintApi, cfg: AgentConfig, transport) -> None:
    mode = getattr(transport, "mode", "") or cfg.transport
    try:
        data = api.heartbeat(
            agent_id=cfg.agent_id,
            device_label=cfg.device_label,
            transport=mode,
            os_name=detect_os_name(),
            agent_version=AGENT_VERSION,
            printer_status="online",
            meta={"poll_seconds": cfg.poll_seconds},
        )
        online = data.get("is_online") if isinstance(data, dict) else None
        print(f"  heartbeat ok agent_id={cfg.agent_id} online={online}", flush=True)
    except PrintApiError as exc:
        print(f"  heartbeat failed: {exc}", flush=True)


def build_transport(cfg: AgentConfig):
    if cfg.transport == "dry-run":
        return DryRunTransport()
    if cfg.transport == "usb":
        return UsbTransport(cfg.usb)
    if cfg.transport in ("bluetooth", "bt", "serial"):
        bt = cfg.bluetooth
        return BluetoothTransport(
            bt.port,
            bt.baudrate,
            address=bt.address,
            settle_seconds=bt.settle_seconds,
            drain_seconds=bt.drain_seconds,
            force_reconnect=bt.force_reconnect,
        )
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


def process_one(
    api: PrintApi,
    transport,
    job: dict,
    device_label: str,
    *,
    cols: int = 32,
    print_qr: bool = True,
    kot_layout: dict | None = None,
) -> None:
    job_id = str(job["id"])
    kind = job.get("kind")

    def label_now() -> str:
        mode = getattr(transport, "mode", "") or ""
        if mode == "usb":
            return "foodchow-usb"
        if mode == "bluetooth":
            return "foodchow-bt"
        if mode == "network":
            return "foodchow-wifi"
        return device_label

    station = job.get("station_code") or (job.get("payload") or {}).get("station_code") or ""
    print(f"job {job_id} kind={kind}" + (f" station={station}" if station else ""))
    try:
        api.ack(job_id, status="printing", device_label=label_now())
    except PrintApiError as exc:
        print(f"  ack printing failed: {exc}")

    try:
        payload = render_job(job, cols=cols, qr=print_qr, kot_layout=kot_layout)
        n = transport.write(payload)
        mode = getattr(transport, "mode", "") or "transport"
        print(f"  wrote {n} bytes via {mode}")
        api.ack(job_id, status="printed", device_label=label_now())
        print("  ack printed")
    except Exception as exc:
        msg = str(exc)[:500]
        print(f"  FAIL: {msg}")
        try:
            api.ack(
                job_id,
                status="failed",
                error_message=msg,
                device_label=label_now(),
            )
        except PrintApiError as ack_exc:
            print(f"  ack failed also: {ack_exc}")


def run_loop(config_path: Path, transport_override: str | None = None) -> None:
    cfg = apply_transport_override(with_libusb(load_config(config_path)), transport_override)
    if not cfg.token or cfg.token.startswith("REPLACE"):
        raise SystemExit(
            "Set token in config.yaml (Superadmin → Printer → Create token)"
        )
    # tenant_slug optional — PrintAgent token identifies the shop

    api = PrintApi(cfg)
    transport = build_transport(cfg)
    tenant_label = cfg.tenant_slug or "(from token)"
    print(
        f"MeelMate print agent v{AGENT_VERSION} · tenant={tenant_label} "
        f"agent_id={cfg.agent_id} transport={cfg.transport} paper={cfg.paper_mm}mm/{cfg.cols}col "
        f"poll={cfg.poll_seconds}s heartbeat={cfg.heartbeat_seconds}s "
        f"stations={','.join(cfg.stations) or 'all'} drawer={'on' if cfg.cash_drawer else 'off'}",
        flush=True,
    )
    try:
        transport.open()
    except (UsbTransportError, BluetoothTransportError, NetworkTransportError, AutoTransportError) as exc:
        raise SystemExit(str(exc)) from exc

    send_heartbeat(api, cfg, transport)
    last_hb = time.monotonic()

    try:
        while True:
            now = time.monotonic()
            if now - last_hb >= cfg.heartbeat_seconds:
                send_heartbeat(api, cfg, transport)
                last_hb = now

            try:
                jobs = api.list_pending(limit=10)
            except PrintApiError as exc:
                print(f"poll error: {exc}", flush=True)
                time.sleep(cfg.poll_seconds)
                continue

            if not jobs:
                time.sleep(cfg.poll_seconds)
                continue

            for job in jobs:
                process_one(
                    api, transport, job, cfg.device_label, cols=cfg.cols, print_qr=cfg.print_qr,
                    kot_layout=cfg.kot_layout,
                )
            time.sleep(0.3)
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        transport.close()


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
        except (
            UsbTransportError,
            BluetoothTransportError,
            NetworkTransportError,
            AutoTransportError,
        ) as exc:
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
            n = transport.write(data)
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
        api = PrintApi(cfg)
        transport = build_transport(cfg)
        print(f"once transport={cfg.transport}")
        try:
            transport.open()
        except (
            UsbTransportError,
            BluetoothTransportError,
            NetworkTransportError,
            AutoTransportError,
        ) as exc:
            raise SystemExit(str(exc)) from exc
        try:
            jobs = api.list_pending(limit=20)
            if not jobs:
                print("no pending jobs")
                return
            for job in jobs:
                process_one(
                    api, transport, job, cfg.device_label, cols=cfg.cols, print_qr=cfg.print_qr,
                    kot_layout=cfg.kot_layout,
                )
        finally:
            transport.close()
        return

    run_loop(config_path, transport_override=args.transport)


if __name__ == "__main__":
    main(sys.argv[1:])
