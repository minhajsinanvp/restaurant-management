# Generated manually for TAKEN status choice

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("orders", "0004_order_is_active_orderitem_is_active"),
    ]

    operations = [
        migrations.AlterField(
            model_name="order",
            name="status",
            field=models.CharField(
                choices=[
                    ("OPEN", "Open"),
                    ("SENT", "Sent"),
                    ("READY", "Ready"),
                    ("TAKEN", "Taken"),
                    ("SERVED", "Served"),
                    ("PAID", "Paid"),
                    ("CANCELLED", "Cancelled"),
                ],
                default="OPEN",
                max_length=16,
            ),
        ),
    ]
