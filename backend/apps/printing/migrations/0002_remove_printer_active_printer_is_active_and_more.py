from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("printing", "0001_initial"),
    ]

    operations = [
        migrations.RenameField(
            model_name="printer",
            old_name="active",
            new_name="is_active",
        ),
        migrations.AlterField(
            model_name="printer",
            name="is_active",
            field=models.BooleanField(
                db_index=True,
                default=True,
                help_text="False = soft-deleted. Set True in Django admin to recover.",
            ),
        ),
        migrations.AddField(
            model_name="printjob",
            name="is_active",
            field=models.BooleanField(
                db_index=True,
                default=True,
                help_text="False = soft-deleted. Set True in Django admin to recover.",
            ),
        ),
    ]
