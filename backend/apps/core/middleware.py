from __future__ import annotations

import logging
import uuid

from django.utils.deprecation import MiddlewareMixin

from apps.core.models import Tenant

logger = logging.getLogger(__name__)

REQUEST_ID_HEADER = "HTTP_X_REQUEST_ID"
TENANT_SLUG_HEADER = "HTTP_X_TENANT_SLUG"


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
    Resolve tenant from X-Tenant-Slug (Sprint 1).
    Later: subdomain from Host + TenantDomain mapping.
    """

    def process_request(self, request):
        request.tenant = None
        slug = request.META.get(TENANT_SLUG_HEADER)
        if not slug:
            return None
        try:
            request.tenant = Tenant.objects.select_related("plan").get(slug=slug)
        except Tenant.DoesNotExist:
            logger.warning("unknown_tenant_slug", extra={"tenant_slug": slug})
            request.tenant = None
        return None
