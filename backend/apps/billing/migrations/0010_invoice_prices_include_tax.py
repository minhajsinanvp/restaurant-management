from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('billing', '0009_packing_charge'),
    ]

    operations = [
        migrations.AddField(
            model_name='invoice',
            name='prices_include_tax',
            field=models.BooleanField(db_default=False, default=False),
        ),
    ]
