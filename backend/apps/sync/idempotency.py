"""
Replay-safe mutations via the ``Idempotency-Key`` header (docs/v2/types/offline.md).

Put ``@idempotent`` directly above the view function, *below* ``@api_view`` and
``@permission_classes``, so it runs after DRF authentication and permission checks::

    @api_view(["POST"])
    @permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
    @idempotent
    def add_line(request, order_id): ...

Without the header (or on GET/HEAD/OPTIONS) the view runs exactly as before. With it:

- the view runs inside ``transaction.atomic()`` together with an ``IdempotencyRecord``
  insert for ``(tenant, key)``; a 2xx response is stored on that row and committed with
  the mutation, any other outcome leaves no row;
- a repeat with the same key and the same request returns the stored response
  (``meta.replayed = true`` + ``Idempotent-Replayed: true``) without calling the view;
- same key with a different request, or by another user, → 409 ``idempotency_conflict``;
- a concurrent request with the same key blocks on the unique index until the first
  transaction ends, then replays (first succeeded) or runs (first failed).
"""
from __future__ import annotations

import copy
import functools
import hashlib
import json
import re
from typing import Any

from django.db import IntegrityError, transaction
from rest_framework import status
from rest_framework.response import Response
from rest_framework.utils.encoders import JSONEncoder

from apps.core.exceptions import error_envelope
from apps.sync.models import IdempotencyRecord

IDEMPOTENCY_HEADER = "Idempotency-Key"
REPLAYED_HEADER = "Idempotent-Replayed"
IDEMPOTENCY_CONFLICT = "idempotency_conflict"
INVALID_IDEMPOTENCY_KEY = "invalid_idempotency_key"

_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_CLAIM_ATTEMPTS = 3


class _FingerprintEncoder(JSONEncoder):
    """DRF's encoder (Decimal, UUID, dates…) with a repr() fallback for odd values."""

    def default(self, obj):  # noqa: D401 - json hook
        try:
            return super().default(obj)
        except TypeError:
            return repr(obj)


def _plain(data: Any) -> Any:
    if hasattr(data, "lists"):  # QueryDict (form / multipart)
        return {k: v for k, v in data.lists()}
    return data


def request_fingerprint(request) -> str:
    """sha256 of method + path + query + canonical JSON body (empty body == ``{}``)."""
    body = _plain(request.data) or {}
    query = sorted((k, sorted(v)) for k, v in request.query_params.lists())
    raw = json.dumps(
        {"method": request.method, "path": request.path, "query": query, "body": body},
        cls=_FingerprintEncoder,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _json_safe(data: Any) -> Any:
    return json.loads(json.dumps(data, cls=_FingerprintEncoder))


def _error(code: str, message: str, http_status: int, request_id: str | None) -> Response:
    return Response(
        error_envelope(code=code, message=message, request_id=request_id),
        status=http_status,
    )


def _view_name(request) -> str:
    match = getattr(request, "resolver_match", None)
    return (getattr(match, "view_name", "") or "")[:128]


def _claim(*, tenant, key: str, user, request, fingerprint: str):
    """Insert the reservation row, or lock and return the committed one.

    Returns ``(record, created)``. Must run inside ``transaction.atomic``.
    """
    for _ in range(_CLAIM_ATTEMPTS):
        try:
            with transaction.atomic():  # savepoint: an IntegrityError keeps the outer txn usable
                record = IdempotencyRecord.objects.create(
                    tenant=tenant,
                    key=key,
                    user=user,
                    method=request.method,
                    path=request.path[:512],
                    view_name=_view_name(request),
                    request_hash=fingerprint,
                )
            return record, True
        except IntegrityError:
            pass
        existing = (
            IdempotencyRecord.objects.for_tenant(tenant)
            .select_for_update()
            .filter(key=key)
            .first()
        )
        if existing is not None:
            return existing, False
        # Row vanished between the conflict and the read (purged); try the insert again.
    raise IntegrityError("Could not claim idempotency key")  # pragma: no cover


def _replay(record: IdempotencyRecord) -> Response:
    body = copy.deepcopy(record.response_body)
    if isinstance(body, dict) and isinstance(body.get("meta"), dict):
        body["meta"]["replayed"] = True
    return Response(
        body,
        status=record.response_status,
        headers={REPLAYED_HEADER: "true"},
    )


def idempotent(view_func):
    """Make a mutating DRF function view replay-safe when ``Idempotency-Key`` is sent."""

    @functools.wraps(view_func)
    def wrapper(request, *args, **kwargs):
        raw_key = request.headers.get(IDEMPOTENCY_HEADER)
        if raw_key is None or request.method not in _MUTATING_METHODS:
            return view_func(request, *args, **kwargs)
        tenant = getattr(request, "tenant", None)
        user = getattr(request, "user", None)
        if tenant is None or user is None or not getattr(user, "is_authenticated", False):
            # Let the view answer (tenant_required / auth_required) as it always has.
            return view_func(request, *args, **kwargs)

        rid = getattr(request, "request_id", None)
        key = raw_key.strip()
        if not _KEY_RE.match(key):
            return _error(
                INVALID_IDEMPOTENCY_KEY,
                "Idempotency-Key must be 1-128 characters: letters, digits, '.', '_', ':' or '-'.",
                status.HTTP_400_BAD_REQUEST,
                rid,
            )
        fingerprint = request_fingerprint(request)

        with transaction.atomic():
            record, created = _claim(
                tenant=tenant, key=key, user=user, request=request, fingerprint=fingerprint
            )
            if not created:
                if record.user_id != user.pk:
                    return _error(
                        IDEMPOTENCY_CONFLICT,
                        "This Idempotency-Key was already used by another user.",
                        status.HTTP_409_CONFLICT,
                        rid,
                    )
                if record.request_hash != fingerprint:
                    return _error(
                        IDEMPOTENCY_CONFLICT,
                        "This Idempotency-Key was already used for a different request.",
                        status.HTTP_409_CONFLICT,
                        rid,
                    )
                if record.response_status is None:  # pragma: no cover - not visible cross-txn
                    return _error(
                        IDEMPOTENCY_CONFLICT,
                        "A request with this Idempotency-Key is still being processed.",
                        status.HTTP_409_CONFLICT,
                        rid,
                    )
                return _replay(record)

            # An exception propagates out of the atomic block: mutation and record roll back.
            response = view_func(request, *args, **kwargs)
            data = getattr(response, "data", None)
            if 200 <= response.status_code < 300 and data is not None:
                record.response_status = response.status_code
                record.response_body = _json_safe(data)
                record.save(update_fields=["response_status", "response_body"])
            else:
                # Errors are not cached: a retry with the same key runs again.
                record.delete()
            return response

    wrapper.idempotent = True
    return wrapper
