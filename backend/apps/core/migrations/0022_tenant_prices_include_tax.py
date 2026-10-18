from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0021_tenant_public_page'),
    ]

    operations = [
        migrations.AddField(
            model_name='tenant',
            name='prices_include_tax',
            field=models.BooleanField(db_default=False, default=False),
        ),
    ]
