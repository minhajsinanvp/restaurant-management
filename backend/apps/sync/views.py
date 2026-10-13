from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.core.exceptions import envelope, error_envelope
from apps.sync.serializers import SyncBatchInSerializer, SyncTransactionOutSerializer
from apps.sync.services import ingest_transaction
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.SYNC_WRITE)])
def sync_transactions(request):
    tenant = getattr(request, "tenant", None)
    if tenant is None:
        return Response(
            error_envelope(
                code="tenant_required",
                message="X-Tenant-Slug required",
                request_id=getattr(request, "request_id", None),
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    ser = SyncBatchInSerializer(data=request.data)
    ser.is_valid(raise_exception=True)

    results = []
    for item in ser.validated_data["transactions"]:
        row, created = ingest_transaction(
            tenant=tenant,
            client_uuid=item["client_uuid"],
            kind=item["kind"],
            payload=item["payload"],
        )
        if not created and row.status != row.Status.DUPLICATE:
            # mark semantic duplicate for response clarity without mutating first accept
            pass
        out = SyncTransactionOutSerializer(row).data
        out["created"] = created
        results.append(out)

    return Response(
        envelope(data={"results": results}, request_id=getattr(request, "request_id", None)),
        status=status.HTTP_200_OK,
    )
