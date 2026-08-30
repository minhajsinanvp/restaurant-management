from rest_framework import viewsets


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

    def get_queryset(self):
        qs = super().get_queryset()
        tenant = get_request_tenant(self.request)
        if tenant is None:
            return qs.none()
        return qs.filter(tenant=tenant)

    def perform_create(self, serializer):
        serializer.save(tenant=get_request_tenant(self.request))
