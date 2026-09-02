import uuid

from django.db import models

from apps.tenants.models import TenantOwnedModel


class TableStatus(models.TextChoices):
    FREE = "FREE", "Free"
    OCCUPIED = "OCCUPIED", "Occupied"
    BILLING = "BILLING", "Billing"


class TableGroupKind(models.TextChoices):
    SHARED = "SHARED", "Shared seating"
    FAMILY = "FAMILY", "Family group"
    COMBINED = "COMBINED", "Combined tables"


class RestaurantFloor(TenantOwnedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=64)
    sort_order = models.IntegerField(default=0)
    entrance_x = models.PositiveSmallIntegerField(null=True, blank=True)
    entrance_y = models.PositiveSmallIntegerField(null=True, blank=True)
    entrance_left_pct = models.FloatField(null=True, blank=True)
    entrance_top_pct = models.FloatField(null=True, blank=True)
    billing_x = models.PositiveSmallIntegerField(null=True, blank=True)
    billing_y = models.PositiveSmallIntegerField(null=True, blank=True)
    billing_left_pct = models.FloatField(null=True, blank=True)
    billing_top_pct = models.FloatField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"], name="uniq_restaurant_floor_per_tenant"),
        ]

    def __str__(self):
        return self.name


class FloorArea(TenantOwnedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    floor = models.ForeignKey(
        RestaurantFloor,
        on_delete=models.CASCADE,
        related_name="areas",
    )
    name = models.CharField(max_length=64)
    sort_order = models.IntegerField(default=0)
    layout_x = models.PositiveSmallIntegerField(default=0)
    layout_y = models.PositiveSmallIntegerField(default=0)
    layout_w = models.PositiveSmallIntegerField(default=6)
    layout_h = models.PositiveSmallIntegerField(default=5)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [
            models.UniqueConstraint(fields=["floor", "name"], name="uniq_floor_area_per_floor"),
        ]

    def __str__(self):
        return self.name


class TableGroup(TenantOwnedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=64)
    kind = models.CharField(max_length=16, choices=TableGroupKind.choices, default=TableGroupKind.FAMILY)
    primary_table = models.ForeignKey(
        "DiningTable",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="primary_for_groups",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"], name="uniq_table_group_per_tenant"),
        ]

    def __str__(self):
        return self.name


class DiningTable(TenantOwnedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=64)
    seats = models.IntegerField(default=4)
    is_shareable = models.BooleanField(default=False)
    group = models.ForeignKey(
        TableGroup,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tables",
    )
    zone = models.CharField(max_length=64, blank=True, null=True)
    area = models.ForeignKey(
        FloorArea,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tables",
    )
    pos_x = models.PositiveSmallIntegerField(default=0)
    pos_y = models.PositiveSmallIntegerField(default=0)
    floor_x = models.PositiveSmallIntegerField(default=0)
    floor_y = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(max_length=16, choices=TableStatus.choices, default=TableStatus.FREE)
    sort_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"], name="uniq_table_per_tenant"),
        ]

    def __str__(self):
        return self.name
