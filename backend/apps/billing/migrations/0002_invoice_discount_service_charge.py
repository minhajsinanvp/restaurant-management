# Generated manually for discount / service charge fields

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("billing", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="invoice",
            name="discount_amount",
            field=models.DecimalField(decimal_places=2, default=0, max_digits=12),
        ),
        migrations.AddField(
            model_name="invoice",
            name="discount_reason",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
        migrations.AddField(
            model_name="invoice",
            name="discount_type",
            field=models.CharField(
                choices=[
                    ("none", "None"),
                    ("percent", "Percent"),
                    ("fixed", "Fixed"),
                ],
                default="none",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="invoice",
            name="discount_value",
            field=models.DecimalField(decimal_places=2, default=0, max_digits=12),
        ),
        migrations.AddField(
            model_name="invoice",
            name="service_charge_amount",
            field=models.DecimalField(decimal_places=2, default=0, max_digits=12),
        ),
        migrations.AddField(
            model_name="invoice",
            name="service_charge_type",
            field=models.CharField(
                choices=[
                    ("none", "None"),
                    ("percent", "Percent"),
                    ("fixed", "Fixed"),
                ],
                default="none",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="invoice",
            name="service_charge_value",
            field=models.DecimalField(decimal_places=2, default=0, max_digits=12),
        ),
    ]
