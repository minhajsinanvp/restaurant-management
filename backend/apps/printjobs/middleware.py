"""Idle print-app poll answered before the shop lookup — print-jobs.md § Idle answer before
the shop lookup (call audit 2026-12-12, deploy B).

Each print app asks "any job?" every second; in an idle shop the answer is always ``[]``.
The view already answers that from the cache, but only after the middleware's shop + branch
lookup and the token lookup (3 queries). This step answers the same ``[]`` with no query when
the token hash is the one a full poll last accepted for the shop and the shop is idle for this
app. It can only ever say "nothing"; everything else goes the normal way.
"""
from __future__ import annotations

import logging

from django.http import JsonResponse
from django.utils.text import slugify

from apps.core.exceptions import envelope
from apps.core.middleware import TENANT_SLUG_HEADER
from apps.core.tenant_host import slug_from_host

logger = logging.getLogger(__name__)

POLL_PATH = "/api/v1/print-jobs/"
_KEYWORD = b"printagent"


class PrintAgentIdlePollMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == "GET" and request.path == POLL_PATH:
            try:
                answer = self._idle_answer(request)
            except Exception:  # never break a poll: fall through to the full checks
                logger.warning("idle poll shortcut skipped", exc_info=True)
                answer = None
            if answer is not None:
                return answer
        return self.get_response(request)

    @staticmethod
    def _idle_answer(request):
        params = request.GET
        if params.get("status") not in (None, "pending") or "order" in params:
            return None
        agent_id = slugify(params.get("agent_id") or "")[:64]
        if not agent_id:
            return None
        parts = (request.META.get("HTTP_AUTHORIZATION") or "").encode().split()
        if len(parts) != 2 or parts[0].lower() != _KEYWORD:
            return None
        # Same rule as TenantMiddleware: Host subdomain wins, else X-Tenant-Slug.
        slug = slug_from_host(request.get_host()) or (
            (request.META.get(TENANT_SLUG_HEADER) or "").strip().lower() or None
        )
        if not slug:
            return None

        from apps.printjobs.services import idle_poll_tenant_id

        if idle_poll_tenant_id(slug=slug, token=parts[1].decode(), agent_id=agent_id) is None:
            return None
        rid = getattr(request, "request_id", None)
        return JsonResponse(envelope(data=[], request_id=rid))
