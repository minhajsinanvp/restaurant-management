from apps.accounts.models import Role
from apps.accounts.permissions import IsTenantAdmin, IsTenantStaff
from apps.catalog.models import Category, MenuItem
from apps.catalog.serializers import CategorySerializer, MenuItemSerializer
from apps.tenants.viewsets import TenantScopedViewSet, get_request_tenant


class CategoryViewSet(TenantScopedViewSet):
    queryset = Category.objects.all()
    serializer_class = CategorySerializer
    permission_classes = [IsTenantStaff]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.user.role == Role.STAFF:
            qs = qs.filter(active=True)
        return qs

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsTenantAdmin()]
        return super().get_permissions()


class MenuItemViewSet(TenantScopedViewSet):
    queryset = MenuItem.objects.select_related("category").all()
    serializer_class = MenuItemSerializer
    permission_classes = [IsTenantStaff]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.user.role == Role.STAFF:
            qs = qs.filter(category__active=True, available=True)
        return qs

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsTenantAdmin()]
        return super().get_permissions()

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["tenant"] = get_request_tenant(self.request)
        return context
