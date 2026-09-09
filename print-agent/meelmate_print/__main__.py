from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from meelmate_print.api import PrintApi, PrintApiError
from meelmate_print.auto_transport import AutoTransport, AutoTransportError
from meelmate_print.bluetooth_transport import BluetoothTransport, BluetoothTransportError
from meelmate_print.config import AgentConfig, BluetoothConfig, UsbConfig, load_config
from meelmate_print.render import render_job
from meelmate_print.usb_transport import DryRunTransport, UsbTransport, UsbTransportError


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
        )
    if cfg.transport in ("auto", "both"):
        return AutoTransport(cfg)
    raise SystemExit(
        f"Unknown transport: {cfg.transport} (use auto|usb|bluetooth|dry-run)"
    )


def process_one(api: PrintApi, transport, job: dict, device_label: str) -> None:
    job_id = str(job["id"])
    kind = job.get("kind")

    def label_now() -> str:
        mode = getattr(transport, "mode", "") or ""
        if mode == "usb":
            return "foodchow-usb"
        if mode == "bluetooth":
            return "foodchow-bt"
        return device_label

    print(f"job {job_id} kind={kind}")
    try:
        api.ack(job_id, status="printing", device_label=label_now())
    except PrintApiError as exc:
        print(f"  ack printing failed: {exc}")

    try:
        payload = render_job(job)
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


def run_loop(config_path: Path) -> None:
    cfg = with_libusb(load_config(config_path))
    if not cfg.token or cfg.token.startswith("REPLACE"):
        raise SystemExit("Set token in config.yaml (DRF Token from login)")
    if not cfg.tenant_slug:
        raise SystemExit("Set tenant_slug in config.yaml")

    api = PrintApi(cfg)
    transport = build_transport(cfg)
    print(
        f"MeelMate print agent · tenant={cfg.tenant_slug} "
        f"transport={cfg.transport} poll={cfg.poll_seconds}s"
    )
    try:
        transport.open()
    except (UsbTransportError, BluetoothTransportError, AutoTransportError) as exc:
        raise SystemExit(str(exc)) from exc

    try:
        while True:
            try:
                jobs = api.list_pending(limit=10)
            except PrintApiError as exc:
                print(f"poll error: {exc}")
                time.sleep(cfg.poll_seconds)
                continue

            if not jobs:
                time.sleep(cfg.poll_seconds)
                continue

            for job in jobs:
                process_one(api, transport, job, cfg.device_label)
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
        "--once",
        action="store_true",
        help="Process pending jobs once then exit",
    )
    parser.add_argument(
        "--test-page",
        action="store_true",
        help="Print local USB test page (no API) then exit",
    )
    args = parser.parse_args(argv)
    config_path = Path(args.config)

    if args.test_page:
        if config_path.exists():
            cfg = with_libusb(load_config(config_path))
        else:
            cfg = AgentConfig(
                api_base="",
                tenant_slug="",
                token="",
                poll_seconds=2,
                device_label="test",
                transport="usb",
                usb=UsbConfig(0x0456, 0x0808, bundled_libusb_path()),
                bluetooth=BluetoothConfig(),
            )
        transport = build_transport(cfg)
        transport.open()
        try:
            data = (
                b"\x1b\x40"
                b"\x1d\x21\x11"
                b"MEELMATE\n"
                b"\x1d\x21\x00"
                b"\x1b\x61\x01"
                b"USB TEST OK\n"
                b"\x1b\x61\x00"
                b"print-agent --test-page\n"
                b"\n\n\n\n"
                b"\x1d\x56\x00"
            )
            n = transport.write(data)
            print(f"test page sent ({n} bytes)")
        finally:
            transport.close()
        return

    if not config_path.exists():
        raise SystemExit(
            f"Missing {config_path}. Copy config.example.yaml → config.yaml"
        )

    if args.once:
        cfg = with_libusb(load_config(config_path))
        api = PrintApi(cfg)
        transport = build_transport(cfg)
        transport.open()
        try:
            jobs = api.list_pending(limit=20)
            if not jobs:
                print("no pending jobs")
                return
            for job in jobs:
                process_one(api, transport, job, cfg.device_label)
        finally:
            transport.close()
        return

    run_loop(config_path)


if __name__ == "__main__":
    main(sys.argv[1:])
