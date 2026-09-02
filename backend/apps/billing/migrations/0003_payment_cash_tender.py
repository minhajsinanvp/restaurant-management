# Generated manually for cash tender / change on close

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("billing", "0002_payment_is_active_restaurantsettings_is_active"),
    ]

    operations = [
        migrations.AddField(
            model_name="payment",
            name="amount_tendered",
            field=models.IntegerField(
                blank=True,
                help_text="Cash given by guest (table total). Optional.",
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="payment",
            name="change_due",
            field=models.IntegerField(
                blank=True,
                help_text="Change returned (tendered − bill). Optional.",
                null=True,
            ),
        ),
    ]
