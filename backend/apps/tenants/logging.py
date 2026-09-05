from apps.tenants.models import AuditLog


def actor_label(user) -> str:
    if user is None:
        return "system"
    name = (getattr(user, "name", None) or "").strip()
    username = (getattr(user, "username", None) or "").strip()
    if name and username:
        return f"{name} ({username})"
    return username or name or str(getattr(user, "pk", "unknown"))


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
    if user is None and request is not None:
        candidate = getattr(request, "user", None)
        if candidate is not None and getattr(candidate, "is_authenticated", False):
            user = candidate

    ip = None
    if request is not None:
        xff = request.META.get("HTTP_X_FORWARDED_FOR")
        ip = xff.split(",")[0].strip() if xff else request.META.get("REMOTE_ADDR")

    meta = dict(metadata or {})
    if user is not None and "by_username" not in meta:
        meta["by_username"] = getattr(user, "username", None)
        meta["by_user_id"] = str(getattr(user, "pk", ""))
        meta["by_role"] = getattr(user, "role", None)

    AuditLog.objects.create(
        tenant=tenant,
        user=user,
        action=action,
        message=message,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id else "",
        metadata=meta,
        ip_address=ip,
    )
