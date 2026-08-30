import uuid

from django.db import migrations, models
import django.db.models.deletion


def seed_areas_and_positions(apps, schema_editor):
    Tenant = apps.get_model("tenants", "Tenant")
    FloorArea = apps.get_model("floor", "FloorArea")
    DiningTable = apps.get_model("floor", "DiningTable")

    for tenant in Tenant.objects.all():
        tables = list(DiningTable.objects.filter(tenant=tenant).order_by("sort_order", "name"))
        if not tables:
            continue

        zones: dict[str, object] = {}
        for table in tables:
            zone_name = (table.zone or "Main hall").strip() or "Main hall"
            if zone_name not in zones:
                zones[zone_name] = FloorArea.objects.create(
                    tenant=tenant,
                    name=zone_name,
                    sort_order=len(zones),
                )
            area = zones[zone_name]
            area_tables = [t for t in tables if ((t.zone or "Main hall").strip() or "Main hall") == zone_name]
            index = area_tables.index(table)
            table.area_id = area.id
            table.pos_x = index % 6
            table.pos_y = index // 6
            table.save(update_fields=["area_id", "pos_x", "pos_y"])


class Migration(migrations.Migration):

    dependencies = [
        ("floor", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="FloorArea",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("name", models.CharField(max_length=64)),
                ("sort_order", models.IntegerField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "tenant",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="%(class)ss",
                        to="tenants.tenant",
                    ),
                ),
            ],
            options={
                "ordering": ["sort_order", "name"],
            },
        ),
        migrations.AddConstraint(
            model_name="floorarea",
            constraint=models.UniqueConstraint(
                fields=("tenant", "name"), name="uniq_floor_area_per_tenant"
            ),
        ),
        migrations.AddField(
            model_name="diningtable",
            name="area",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="tables",
                to="floor.floorarea",
            ),
        ),
        migrations.AddField(
            model_name="diningtable",
            name="pos_x",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="diningtable",
            name="pos_y",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.RunPython(seed_areas_and_positions, migrations.RunPython.noop),
    ]
