from __future__ import annotations

from typing import Any

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler

from apps.core.api_errors import (  # noqa: F401  re-exported
    RoleForbidden,
    StaffLoginRequired,
    TenantMismatch,
    TenantRequired,
)


def envelope(*, data: Any = None, request_id: str | None = None, meta: dict | None = None) -> dict:
    payload_meta = {"request_id": request_id or "-"}
    if meta:
        payload_meta.update(meta)
    return {"ok": True, "data": data, "meta": payload_meta}


def error_envelope(
    *,
    code: str,
    message: str,
    details: Any = None,
    request_id: str | None = None,
) -> dict:
    return {
        "ok": False,
        "error": {"code": code, "message": message, "details": details or {}},
        "meta": {"request_id": request_id or "-"},
    }


def envelope_exception_handler(exc, context):
    response = exception_handler(exc, context)
    request = context.get("request")
    request_id = getattr(request, "request_id", None) if request else None

    if response is None:
        return Response(
            error_envelope(
                code="server_error",
                message="Internal server error",
                request_id=request_id,
            ),
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    details = response.data
    message = "Request failed"
    code = "error"
    if isinstance(details, dict):
        if "detail" in details:
            message = str(details["detail"])
            code = "detail"
            # Prefer the exception's machine code (not_authenticated, permission_denied,
            # tenant_mismatch, role_forbidden, throttled, ...) when DRF exposes one.
            get_codes = getattr(exc, "get_codes", None)
            exc_code = get_codes() if callable(get_codes) else None
            if isinstance(exc_code, str) and exc_code:
                code = exc_code
        else:
            code = "validation_error"
            message = "Validation failed"
    return Response(
        error_envelope(
            code=code,
            message=message,
            details=details,
            request_id=request_id,
        ),
        status=response.status_code,
    )
