from django.db import migrations, models

FLOOR_COLS = 18
FLOOR_ROWS = 12


def grid_to_pct(x, y):
    return ((x + 0.5) / FLOOR_COLS) * 100, ((y + 0.5) / FLOOR_ROWS) * 100


def forwards(apps, schema_editor):
    RestaurantFloor = apps.get_model("floor", "RestaurantFloor")
    for floor in RestaurantFloor.objects.all():
        changed = False
        if floor.entrance_x is not None and floor.entrance_y is not None:
            floor.entrance_left_pct, floor.entrance_top_pct = grid_to_pct(floor.entrance_x, floor.entrance_y)
            changed = True
        if floor.billing_x is not None and floor.billing_y is not None:
            floor.billing_left_pct, floor.billing_top_pct = grid_to_pct(floor.billing_x, floor.billing_y)
            changed = True
        if changed:
            floor.save(
                update_fields=[
                    "entrance_left_pct",
                    "entrance_top_pct",
                    "billing_left_pct",
                    "billing_top_pct",
                ]
            )


class Migration(migrations.Migration):
    dependencies = [
        ("floor", "0004_restaurant_floors"),
    ]

    operations = [
        migrations.AddField(
            model_name="restaurantfloor",
            name="entrance_left_pct",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="restaurantfloor",
            name="entrance_top_pct",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="restaurantfloor",
            name="billing_left_pct",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="restaurantfloor",
            name="billing_top_pct",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
