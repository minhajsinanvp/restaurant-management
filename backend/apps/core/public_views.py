"""Anonymous shop page endpoint — docs/v2/types/shop-page.md."""
from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.core.exceptions import envelope, error_envelope
from apps.core.shop_page import is_page_published, public_page_payload
from apps.core.throttling import ShopPageRateThrottle


@api_view(["GET"])
@permission_classes([AllowAny])
@throttle_classes([ShopPageRateThrottle])
def public_shop_page(request):
    """Landing page data for the shop on this host / ``X-Tenant-Slug``."""
    rid = getattr(request, "request_id", None)
    tenant = getattr(request, "tenant", None)
    if tenant is None:
        return Response(
            error_envelope(code="not_found", message="Shop not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    if not is_page_published(tenant):
        return Response(
            error_envelope(
                code="page_not_published",
                message="This shop has no public page",
                request_id=rid,
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    response = Response(envelope(data=public_page_payload(tenant, request), request_id=rid))
    response["Cache-Control"] = "public, max-age=60"
    return response
