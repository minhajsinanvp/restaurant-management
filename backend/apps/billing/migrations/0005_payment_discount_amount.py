# Generated manually for bill discount on close

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("billing", "0004_kitchen_alert_minutes"),
    ]

    operations = [
        migrations.AddField(
            model_name="payment",
            name="discount_amount",
            field=models.IntegerField(
                blank=True,
                help_text="Table-level discount in ₹ applied at close (before tax).",
                null=True,
            ),
        ),
    ]
