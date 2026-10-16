"""Opt-in ``?limit=&offset=`` pagination for list endpoints — docs/v2/types/api-envelope.md.

``data`` stays a plain array; page info goes to ``meta.pagination``. Without ``limit`` /
``offset`` a list keeps today's shape, except that endpoints with unbounded growth pass a
``cap`` (newest N rows) and then also report ``meta.pagination`` so clients can see the cut.
"""
from __future__ import annotations

MAX_LIMIT = 200
DEFAULT_LIMIT = 50


class PaginationError(ValueError):
    """Bad ``limit`` / ``offset`` → 400 ``validation_error``."""


def _int_param(raw, name: str) -> int | None:
    if raw is None or str(raw).strip() == "":
        return None
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        raise PaginationError(f"{name} must be an integer")
    if value < 0:
        raise PaginationError(f"{name} must be ≥ 0")
    return value


def page_params(
    params, *, default_limit: int = DEFAULT_LIMIT, max_limit: int = MAX_LIMIT
) -> tuple[int, int] | None:
    """``(limit, offset)`` when the client opted in (sent limit or offset), else ``None``."""
    raw_limit = params.get("limit") if params is not None else None
    raw_offset = params.get("offset") if params is not None else None
    limit = _int_param(raw_limit, "limit")
    offset = _int_param(raw_offset, "offset")
    if limit is None and offset is None:
        return None
    limit = min(limit or default_limit, max_limit)
    return limit, offset or 0


def page_meta(*, limit: int, offset: int, count: int) -> dict:
    next_offset = offset + limit if offset + limit < count else None
    return {"limit": limit, "offset": offset, "count": count, "next_offset": next_offset}


def paginate(
    qs,
    params,
    *,
    cap: int | None = None,
    default_limit: int | None = None,
    max_limit: int = MAX_LIMIT,
):
    """
    ``(rows, meta)`` for a queryset already in its final order.

    * opted in → ``rows = qs[offset:offset+limit]``, ``meta = {"pagination": {...}}``
    * not opted in, ``cap`` set → newest ``cap`` rows + ``meta.pagination`` (offset 0)
    * not opted in, no cap → the queryset unchanged, ``meta = {}``

    ``default_limit`` (when only ``offset`` is sent) defaults to ``cap`` or 50.
    Raises :class:`PaginationError` for a bad parameter.
    """
    pp = page_params(
        params,
        default_limit=min(default_limit or cap or DEFAULT_LIMIT, max_limit),
        max_limit=max_limit,
    )
    if pp is None:
        if cap is None:
            return qs, {}
        pp = (cap, 0)
    limit, offset = pp
    count = qs.count()
    rows = list(qs[offset : offset + limit])
    return rows, {"pagination": page_meta(limit=limit, offset=offset, count=count)}
