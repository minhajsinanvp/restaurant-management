"""Shop setting for the manager PIN (manager-approval.md § Shop setting): a switch (default on,
today's behaviour) and the list of actions that don't ask (default none)."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0028_user_biometric_ref_uniq'),
    ]

    operations = [
        migrations.AddField(
            model_name='tenant',
            name='manager_pin_required',
            field=models.BooleanField(db_default=True, default=True),
        ),
        migrations.AddField(
            model_name='tenant',
            name='manager_pin_skip',
            field=models.JSONField(blank=True, db_default=models.Value([], output_field=models.JSONField()), default=list),
        ),
    ]
