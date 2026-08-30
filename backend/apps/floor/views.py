from rest_framework.exceptions import ValidationError

from apps.accounts.permissions import IsTenantAdmin, IsTenantStaff
from apps.floor.models import DiningTable, FloorArea, RestaurantFloor, TableStatus
from apps.floor.serializers import (
    DiningTableSerializer,
    FloorAreaSerializer,
    RestaurantFloorSerializer,
)
from apps.tenants.viewsets import TenantScopedViewSet


class RestaurantFloorViewSet(TenantScopedViewSet):
    queryset = RestaurantFloor.objects.all()
    serializer_class = RestaurantFloorSerializer
    permission_classes = [IsTenantStaff]

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsTenantAdmin()]
        return super().get_permissions()


class FloorAreaViewSet(TenantScopedViewSet):
    queryset = FloorArea.objects.all()
    serializer_class = FloorAreaSerializer
    permission_classes = [IsTenantStaff]

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsTenantAdmin()]
        return super().get_permissions()

    def perform_destroy(self, instance):
        if instance.tables.exclude(status=TableStatus.FREE).exists():
            raise ValidationError(
                {"detail": "Cannot remove this area while a table is occupied or billing. Clear those tables first."}
            )
        instance.tables.all().delete()
        instance.delete()


class DiningTableViewSet(TenantScopedViewSet):
    queryset = DiningTable.objects.select_related("area").all()
    serializer_class = DiningTableSerializer
    permission_classes = [IsTenantStaff]

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [IsTenantAdmin()]
        return super().get_permissions()
