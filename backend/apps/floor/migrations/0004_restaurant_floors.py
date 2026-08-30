import uuid

import django.db.models.deletion
from django.db import migrations, models


def seed_floors(apps, schema_editor):
    RestaurantFloor = apps.get_model("floor", "RestaurantFloor")
    FloorArea = apps.get_model("floor", "FloorArea")
    DiningTable = apps.get_model("floor", "DiningTable")

    tenant_ids = set(FloorArea.objects.values_list("tenant_id", flat=True))
    tenant_ids.update(DiningTable.objects.values_list("tenant_id", flat=True))

    for tenant_id in tenant_ids:
        floor = RestaurantFloor.objects.create(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            name="Ground floor",
            sort_order=0,
        )
        FloorArea.objects.filter(tenant_id=tenant_id).update(floor_id=floor.id)


class Migration(migrations.Migration):

    dependencies = [
        ("floor", "0003_single_floor_layout"),
    ]

    operations = [
        migrations.CreateModel(
            name="RestaurantFloor",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=64)),
                ("sort_order", models.IntegerField(default=0)),
                ("entrance_x", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("entrance_y", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("billing_x", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("billing_y", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "tenant",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="%(class)s_set",
                        to="tenants.tenant",
                    ),
                ),
            ],
            options={
                "ordering": ["sort_order", "name"],
            },
        ),
        migrations.AddConstraint(
            model_name="restaurantfloor",
            constraint=models.UniqueConstraint(fields=("tenant", "name"), name="uniq_restaurant_floor_per_tenant"),
        ),
        migrations.AddField(
            model_name="floorarea",
            name="floor",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="areas",
                to="floor.restaurantfloor",
            ),
        ),
        migrations.RunPython(seed_floors, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="floorarea",
            name="floor",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="areas",
                to="floor.restaurantfloor",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="floorarea",
            name="uniq_floor_area_per_tenant",
        ),
        migrations.AddConstraint(
            model_name="floorarea",
            constraint=models.UniqueConstraint(fields=("floor", "name"), name="uniq_floor_area_per_floor"),
        ),
    ]
