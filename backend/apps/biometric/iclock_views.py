"""``/iclock/*`` — eSSL / ZKTeco push (ADMS) endpoints. docs/v2/types/biometric.md § Device protocol.

Plain Django views: the firmware fixes the paths, speaks plain HTTP and wants ``text/plain``
(no JSON envelope, no CSRF, no auth header). The device is identified by ``?SN=`` only, so
``resolve_device`` accepts claimed devices of shops with ``hr.biometric`` and nothing else.
"""
from __future__ import annotations

import ipaddress
import logging
from collections.abc import Callable

from django.core.exceptions import RequestDataTooBig
from django.http import HttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from apps.biometric.config import effective_settings
from apps.biometric.drivers import get_driver
from apps.biometric.models import AttendanceDevice, DeviceRequestLog
from apps.biometric.services import (
    DeviceRejected,
    apply_command_results,
    ingest_punches,
    next_commands,
    normalize_serial,
    resolve_device,
    shop_tz,
    update_info,
    upsert_device_users,
)
from apps.core.throttling import IclockRateThrottle

logger = logging.getLogger(__name__)

REJECT_TEXT = {
    "not_registered": "Device not registered. Add its serial number in MeelMate Admin.",
    "disabled": "Device disabled in MeelMate.",
    "feature_off": "Biometric attendance is not enabled for this shop.",
}
LOG_BODY_MAX = 4000
LOG_REPLY_MAX = 1000

# (reply text, HTTP status, write a DeviceRequestLog row)
Handler = Callable[..., tuple[str, int, bool]]


def _text(body: str, status: int = 200) -> HttpResponse:
    return HttpResponse(body, content_type="text/plain", status=status)


def _client_ip(throttle: IclockRateThrottle, request) -> str | None:
    raw = (throttle.get_ident(request) or "").strip()
    try:
        return str(ipaddress.ip_address(raw))
    except ValueError:
        return None


def _redact(body: str) -> str:
    """Never keep fingerprint / face template lines, even in the debug log."""
    driver = get_driver("zk_adms")
    kept, dropped = [], 0
    for line in body.splitlines():
        if driver.is_template_line(line):
            dropped += 1
        else:
            kept.append(line)
    text = "\n".join(kept)
    if dropped:
        text = f"{text}\n[{dropped} template line(s) dropped]".strip()
    return text[:LOG_BODY_MAX]


def _log(request, *, device: AttendanceDevice | None, serial: str, status: int, reply: str, body: str, ip):
    try:
        DeviceRequestLog.objects.create(
            device=device,
            serial=serial[:64],
            method=request.method[:8],
            path=request.path[:128],
            query=request.META.get("QUERY_STRING", "")[:512],
            body=_redact(body),
            response_status=status,
            response_body=reply[:LOG_REPLY_MAX],
            ip=ip,
        )
    except Exception:  # the log must never break a device upload
        logger.exception("biometric_request_log_failed")


def _serve(request, handler: Handler, *, log_rejects: bool = True) -> HttpResponse:
    throttle = IclockRateThrottle()
    if not throttle.allow_request(request, None):
        return _text("Too many requests", 429)
    ip = _client_ip(throttle, request)
    serial_raw = request.GET.get("SN") or ""
    try:
        body = request.body.decode("utf-8", errors="replace") if request.method == "POST" else ""
    except RequestDataTooBig:
        return _text("Upload too large", 413)
    serial = normalize_serial(serial_raw)
    if not serial:
        return _text("SN required", 400)
    try:
        device = resolve_device(serial, ip=ip)
    except DeviceRejected as exc:
        reply = REJECT_TEXT.get(exc.reason, "Rejected")
        if log_rejects and exc.device is not None:
            _log(request, device=exc.device, serial=serial, status=403, reply=reply, body=body, ip=ip)
        return _text(reply, 403)
    cfg = effective_settings(device)
    reply, status, log_it = handler(request, device, cfg, body)
    if log_it:
        _log(request, device=device, serial=serial, status=status, reply=reply, body=body, ip=ip)
    return _text(reply, status)


def _handshake(request, device: AttendanceDevice, cfg: dict, body: str):
    update_info(
        device,
        {
            "pushver": request.GET.get("pushver"),
            "language": request.GET.get("language"),
            "device_type": request.GET.get("DeviceType"),
        },
    )
    now_local = timezone.now().astimezone(shop_tz(device.tenant))
    offset_min = int(now_local.utcoffset().total_seconds() // 60)
    ctx = {
        "sn": device.serial_number,
        "att_stamp": device.att_stamp or "0",
        "op_stamp": device.op_stamp or "0",
        "server_time": now_local.strftime("%Y-%m-%d %H:%M:%S"),
        "tz_minutes": offset_min,
        "tz_hours": f"{offset_min / 60:g}",
    }
    return get_driver(device.profile.driver).handshake(device.serial_number, cfg, ctx), 200, True


def _upload(request, device: AttendanceDevice, cfg: dict, body: str):
    driver = get_driver(device.profile.driver)
    table = (request.GET.get("table") or "").strip().upper()
    if table in driver.PUNCH_TABLES:
        punches, skipped = driver.parse_attlog(body)
        stamp = request.GET.get("Stamp") or request.GET.get("AttStamp") or request.GET.get("ATTLOGStamp")
        result = ingest_punches(device, punches, stamp=stamp)
        logger.info(
            "biometric_punches",
            extra={"serial": device.serial_number, "skipped": skipped, **result},
        )
    elif table in driver.USER_TABLES:
        upsert_device_users(device, driver.parse_users(body))
        stamp = request.GET.get("OpStamp") or request.GET.get("OPERLOGStamp") or request.GET.get("Stamp")
        if table == "OPERLOG" and stamp:
            AttendanceDevice.objects.filter(pk=device.pk).update(op_stamp=stamp[:32])
    # Anything else (photos, fingerprint/face templates, unknown tables) is acknowledged and dropped.
    return str(cfg.get("upload_reply") or "OK"), 200, True


def _poll(request, device: AttendanceDevice, cfg: dict, body: str):
    driver = get_driver(device.profile.driver)
    info = request.GET.get("INFO")
    if info:
        update_info(device, driver.parse_info(info))
    wires = next_commands(device, cfg)
    if wires:
        return "\n".join(wires) + "\n", 200, True
    return "OK", 200, bool(cfg.get("log_heartbeats"))


def _command_results(request, device: AttendanceDevice, cfg: dict, body: str):
    driver = get_driver(device.profile.driver)
    source = body if request.method == "POST" else request.META.get("QUERY_STRING", "")
    apply_command_results(device, driver.parse_command_results(source))
    return "OK", 200, True


@csrf_exempt
@require_http_methods(["GET", "POST"])
def cdata(request):
    return _serve(request, _handshake if request.method == "GET" else _upload)


@csrf_exempt
@require_http_methods(["GET"])
def getrequest(request):
    # Heartbeat every few seconds: a pending device would flood the log, so rejects stay quiet.
    return _serve(request, _poll, log_rejects=False)


@csrf_exempt
@require_http_methods(["GET", "POST"])
def devicecmd(request):
    return _serve(request, _command_results)
