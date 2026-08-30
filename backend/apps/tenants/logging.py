from apps.tenants.models import AuditLog


def log_action(
    *,
    action: str,
    message: str,
    tenant=None,
    user=None,
    resource_type: str = "",
    resource_id: str = "",
    metadata=None,
    request=None,
):
    ip = None
    if request is not None:
        xff = request.META.get("HTTP_X_FORWARDED_FOR")
        ip = xff.split(",")[0].strip() if xff else request.META.get("REMOTE_ADDR")

    AuditLog.objects.create(
        tenant=tenant,
        user=user,
        action=action,
        message=message,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id else "",
        metadata=metadata or {},
        ip_address=ip,
    )
