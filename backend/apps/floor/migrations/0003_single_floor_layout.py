import uuid

from django.db import migrations, models


def layout_from_areas(apps, schema_editor):
    FloorArea = apps.get_model("floor", "FloorArea")
    DiningTable = apps.get_model("floor", "DiningTable")

    for tenant_id in FloorArea.objects.values_list("tenant_id", flat=True).distinct():
        areas = list(FloorArea.objects.filter(tenant_id=tenant_id).order_by("sort_order", "name"))
        for index, area in enumerate(areas):
            col = index % 3
            row = index // 3
            area.layout_x = col * 6
            area.layout_y = row * 5
            area.layout_w = 6
            area.layout_h = 5
            area.save(update_fields=["layout_x", "layout_y", "layout_w", "layout_h"])

        for table in DiningTable.objects.filter(tenant_id=tenant_id):
            if table.area_id:
                area = FloorArea.objects.get(id=table.area_id)
                table.floor_x = min(area.layout_x + table.pos_x, 17)
                table.floor_y = min(area.layout_y + table.pos_y, 11)
            else:
                table.floor_x = min(table.pos_x, 17)
                table.floor_y = min(table.pos_y, 11)
            table.save(update_fields=["floor_x", "floor_y"])


class Migration(migrations.Migration):

    dependencies = [
        ("floor", "0002_floorarea_layout"),
    ]

    operations = [
        migrations.AddField(
            model_name="floorarea",
            name="layout_h",
            field=models.PositiveSmallIntegerField(default=5),
        ),
        migrations.AddField(
            model_name="floorarea",
            name="layout_w",
            field=models.PositiveSmallIntegerField(default=6),
        ),
        migrations.AddField(
            model_name="floorarea",
            name="layout_x",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="floorarea",
            name="layout_y",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="diningtable",
            name="floor_x",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="diningtable",
            name="floor_y",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.RunPython(layout_from_areas, migrations.RunPython.noop),
    ]
