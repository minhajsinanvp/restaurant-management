from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("orders", "0005_order_status_taken"),
    ]

    operations = [
        migrations.AddField(
            model_name="orderitem",
            name="portion",
            field=models.CharField(
                choices=[
                    ("FULL", "Full"),
                    ("HALF", "Half"),
                    ("THREE_QUARTER", "Three-quarter"),
                    ("QUARTER", "Quarter"),
                ],
                default="FULL",
                max_length=16,
            ),
        ),
    ]
