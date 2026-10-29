# Service speed (service-speed.md § 1): when a line went to the kitchen and when it was
# ready. Nullable, no backfill — kitchen time starts on release day.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('billing', '0012_invoice_pre_bill_marker'),
        ('catalog', '0012_menuitem_cooking_time'),
        ('core', '0030_shop_data_clear'),
        ('orders', '0014_order_is_quick_bill'),
    ]

    operations = [
        migrations.AddField(
            model_name='orderline',
            name='ready_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='orderline',
            name='sent_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
