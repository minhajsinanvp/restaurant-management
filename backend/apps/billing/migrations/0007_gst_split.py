# Generated manually for GST CGST/SGST invoice split

from django.db import migrations, models


def split_existing_tax(apps, schema_editor):
    RestaurantSettings = apps.get_model("billing", "RestaurantSettings")
    for row in RestaurantSettings.objects.all():
        total = float(row.tax_percent or 0)
        half = round(total / 2, 4) if total else 2.5
        row.cgst_percent = half
        row.sgst_percent = half
        row.save(update_fields=["cgst_percent", "sgst_percent"])


class Migration(migrations.Migration):

    dependencies = [
        ("billing", "0006_tax_inclusive"),
    ]

    operations = [
        migrations.AddField(
            model_name="restaurantsettings",
            name="cgst_percent",
            field=models.FloatField(
                default=2.5,
                help_text="Central GST % (usually half of total GST).",
            ),
        ),
        migrations.AddField(
            model_name="restaurantsettings",
            name="sgst_percent",
            field=models.FloatField(
                default=2.5,
                help_text="State GST % (usually half of total GST).",
            ),
        ),
        migrations.AddField(
            model_name="restaurantsettings",
            name="cgst_label",
            field=models.CharField(default="CGST", max_length=32),
        ),
        migrations.AddField(
            model_name="restaurantsettings",
            name="sgst_label",
            field=models.CharField(default="SGST", max_length=32),
        ),
        migrations.RunPython(split_existing_tax, migrations.RunPython.noop),
    ]
