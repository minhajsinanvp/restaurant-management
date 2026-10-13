"""Public shop resolve + enquiry submit; ops enquiry list."""
from __future__ import annotations

from django.utils.text import slugify
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.core.exceptions import envelope, error_envelope
from apps.core.models import ShopEnquiry, Tenant
from apps.core.permissions import IsPlatformSuperuser
from apps.core.selectors import list_enabled_features
from apps.core.services import PLATFORM_SLUGS
from apps.core.tenant_host import is_reserved_slug
from apps.core.throttling import EnquiryRateThrottle


def _normalize_slug(raw: str) -> str:
    return slugify((raw or "").strip().lower())[:64]


def _enquiry_payload(row: ShopEnquiry) -> dict:
    return {
        "id": str(row.id),
        "requested_slug": row.requested_slug,
        "business_name": row.business_name,
        "contact_name": row.contact_name,
        "email": row.email,
        "phone": row.phone,
        "message": row.message,
        "source_path": row.source_path,
        "status": row.status,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


@api_view(["GET"])
@permission_classes([AllowAny])
def public_shop_resolve(request, slug: str):
    """Does this cafe subdomain map to a live shop?"""
    rid = getattr(request, "request_id", None)
    clean = _normalize_slug(slug)
    if not clean or is_reserved_slug(clean) or clean in PLATFORM_SLUGS:
        return Response(
            envelope(
                data={
                    "exists": False,
                    "slug": clean or slug,
                    "name": None,
                    "features": [],
                },
                request_id=rid,
            )
        )
    tenant = Tenant.objects.filter(slug=clean).first()
    if not tenant:
        return Response(
            envelope(
                data={
                    "exists": False,
                    "slug": clean,
                    "name": None,
                    "features": [],
                },
                request_id=rid,
            )
        )
    return Response(
        envelope(
            data={
                "exists": True,
                "slug": tenant.slug,
                "name": tenant.name,
                "features": list_enabled_features(tenant),
            },
            request_id=rid,
        )
    )


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([EnquiryRateThrottle])
def public_enquiry_create(request):
    rid = getattr(request, "request_id", None)
    data = request.data if isinstance(request.data, dict) else {}
    requested = _normalize_slug(str(data.get("requested_slug") or ""))
    business_name = (data.get("business_name") or "").strip()
    contact_name = (data.get("contact_name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    phone = (data.get("phone") or "").strip()[:32]
    message = (data.get("message") or "").strip()
    source_path = (data.get("source_path") or "").strip()[:128]

    missing = [
        k
        for k, v in (
            ("requested_slug", requested),
            ("business_name", business_name),
            ("contact_name", contact_name),
            ("phone", phone),
        )
        if not v
    ]
    if missing:
        return Response(
            error_envelope(
                code="validation_error",
                message="Missing required fields",
                details={"fields": missing},
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    if is_reserved_slug(requested) or requested in PLATFORM_SLUGS:
        return Response(
            error_envelope(
                code="slug_reserved",
                message="That shop code is reserved",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    if Tenant.objects.filter(slug=requested).exists():
        return Response(
            error_envelope(
                code="shop_exists",
                message="A shop already exists for this subdomain — use login",
                request_id=rid,
            ),
            status=status.HTTP_409_CONFLICT,
        )

    row = ShopEnquiry.objects.create(
        requested_slug=requested,
        business_name=business_name[:255],
        contact_name=contact_name[:255],
        email=email[:254],
        phone=phone,
        message=message,
        source_path=source_path,
    )
    return Response(
        envelope(data=_enquiry_payload(row), request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET"])
@permission_classes([IsPlatformSuperuser])
def ops_enquiries(request):
    rid = getattr(request, "request_id", None)
    rows = ShopEnquiry.objects.all()[:200]
    return Response(
        envelope(data=[_enquiry_payload(r) for r in rows], request_id=rid)
    )


@api_view(["PATCH"])
@permission_classes([IsPlatformSuperuser])
def ops_enquiry_detail(request, enquiry_id):
    rid = getattr(request, "request_id", None)
    try:
        row = ShopEnquiry.objects.get(id=enquiry_id)
    except ShopEnquiry.DoesNotExist:
        return Response(
            error_envelope(
                code="not_found",
                message="Enquiry not found",
                request_id=rid,
            ),
            status=status.HTTP_404_NOT_FOUND,
        )

    next_status = (request.data.get("status") or "").strip().lower()
    valid = {c.value for c in ShopEnquiry.Status}
    if next_status not in valid:
        return Response(
            error_envelope(
                code="validation_error",
                message="Invalid status",
                details={"status": sorted(valid)},
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    row.status = next_status
    row.save(update_fields=["status", "updated_at"])
    return Response(envelope(data=_enquiry_payload(row), request_id=rid))
