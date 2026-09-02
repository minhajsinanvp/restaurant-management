from rest_framework import viewsets

from apps.tenants.logging import log_action


def get_request_tenant(request):
    tenant = getattr(request, "tenant", None)
    if tenant is not None:
        return tenant
    user = getattr(request, "user", None)
    if user and user.is_authenticated and getattr(user, "tenant_id", None):
        return user.tenant
    return None


class TenantScopedViewSet(viewsets.ModelViewSet):
    """Filter queryset and auto-set tenant on create."""

    audit_resource_type: str | None = None

    def _audit_resource_type(self) -> str:
        if self.audit_resource_type:
            return self.audit_resource_type
        return self.queryset.model._meta.model_name

    def _audit_label(self, instance) -> str:
        for field in ("name", "username", "title"):
            val = getattr(instance, field, None)
            if val:
                return str(val)
        return str(instance.pk)

    def get_queryset(self):
        qs = super().get_queryset()
        tenant = get_request_tenant(self.request)
        if tenant is None:
            return qs.none()
        return qs.filter(tenant=tenant)

    def perform_create(self, serializer):
        tenant = get_request_tenant(self.request)
        instance = serializer.save(tenant=tenant)
        rtype = self._audit_resource_type()
        log_action(
            tenant=tenant,
            user=self.request.user,
            action=f"{rtype}.created",
            message=f"{rtype.replace('_', ' ').title()} '{self._audit_label(instance)}' created",
            resource_type=rtype,
            resource_id=instance.pk,
            request=self.request,
        )

    def perform_update(self, serializer):
        instance = serializer.save()
        rtype = self._audit_resource_type()
        log_action(
            tenant=get_request_tenant(self.request),
            user=self.request.user,
            action=f"{rtype}.updated",
            message=f"{rtype.replace('_', ' ').title()} '{self._audit_label(instance)}' updated",
            resource_type=rtype,
            resource_id=instance.pk,
            metadata=dict(self.request.data),
            request=self.request,
        )

    def perform_destroy(self, instance):
        rtype = self._audit_resource_type()
        label = self._audit_label(instance)
        tenant = instance.tenant
        rid = instance.pk
        log_action(
            tenant=tenant,
            user=self.request.user,
            action=f"{rtype}.deleted",
            message=f"{rtype.replace('_', ' ').title()} '{label}' deleted",
            resource_type=rtype,
            resource_id=rid,
            request=self.request,
        )
        instance.delete()
