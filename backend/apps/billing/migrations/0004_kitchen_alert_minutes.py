# Generated manually for kitchen SLA alert minutes

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("billing", "0003_payment_cash_tender"),
    ]

    operations = [
        migrations.AddField(
            model_name="restaurantsettings",
            name="kitchen_alert_minutes",
            field=models.PositiveIntegerField(
                default=15,
                help_text="Minutes in kitchen before ticket turns red and shakes on staff boards.",
            ),
        ),
    ]
