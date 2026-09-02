# Generated manually for Order.follow_up_at

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("orders", "0002_order_served_at"),
    ]

    operations = [
        migrations.AddField(
            model_name="order",
            name="follow_up_at",
            field=models.DateTimeField(
                blank=True,
                help_text="When staff completed the post-serve guest check",
                null=True,
            ),
        ),
    ]
