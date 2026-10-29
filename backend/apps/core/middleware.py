from __future__ import annotations

import logging
import uuid

from django.utils.deprecation import MiddlewareMixin

from apps.core.models import Tenant
from apps.core.tenant_host import slug_from_host

logger = logging.getLogger(__name__)

REQUEST_ID_HEADER = "HTTP_X_REQUEST_ID"
TENANT_SLUG_HEADER = "HTTP_X_TENANT_SLUG"
BRANCH_ID_HEADER = "HTTP_X_BRANCH_ID"
BRANCH_CODE_HEADER = "HTTP_X_BRANCH_CODE"


class CorrelationIdMiddleware(MiddlewareMixin):
    """Attach X-Request-ID to request and response for log correlation."""

    def process_request(self, request):
        request_id = request.META.get(REQUEST_ID_HEADER) or str(uuid.uuid4())
        request.request_id = request_id
        return None

    def process_response(self, request, response):
        request_id = getattr(request, "request_id", None) or str(uuid.uuid4())
        response["X-Request-ID"] = request_id
        return response


class TenantMiddleware(MiddlewareMixin):
    """
    Resolve tenant from Host subdomain (``{slug}.meelmate.in``) or
    ``X-Tenant-Slug``. Host wins when both are present and disagree.
    """

    def process_request(self, request):
        request.tenant = None
        request.branch = None

        host_slug = slug_from_host(request.get_host())
        header_slug = (request.META.get(TENANT_SLUG_HEADER) or "").strip().lower() or None

        slug = host_slug or header_slug
        if not slug:
            return None

        if host_slug and header_slug and host_slug != header_slug:
            logger.warning(
                "tenant_slug_mismatch_prefer_host",
                extra={"host_slug": host_slug, "header_slug": header_slug},
            )

        try:
            request.tenant = (
                Tenant.objects.select_related("plan").get(slug=slug).enable_feature_cache()
            )  # has_feature: one plan query per request (plan-modules.md)
        except Tenant.DoesNotExist:
            logger.warning("unknown_tenant_slug", extra={"tenant_slug": slug})
            request.tenant = None
            return None

        from apps.core.branch_services import resolve_request_branch

        request.branch = resolve_request_branch(
            request.tenant,
            branch_id=request.META.get(BRANCH_ID_HEADER) or None,
            branch_code=request.META.get(BRANCH_CODE_HEADER) or None,
        )
        return None
