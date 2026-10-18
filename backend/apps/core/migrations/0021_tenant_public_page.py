from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0020_tenant_print_copies'),
    ]

    operations = [
        migrations.AddField(
            model_name='tenant',
            name='public_page',
            field=models.JSONField(blank=True, db_default=models.Value({}, output_field=models.JSONField()), default=dict),
        ),
    ]
