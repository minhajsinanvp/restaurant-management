from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("orders", "0006_orderitem_portion"),
    ]

    operations = [
        migrations.AddField(
            model_name="order",
            name="bill_printed_at",
            field=models.DateTimeField(
                blank=True,
                help_text="When a guest bill was printed (staff or cashier) for this order.",
                null=True,
            ),
        ),
    ]
