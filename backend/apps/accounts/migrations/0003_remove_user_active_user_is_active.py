from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0002_unique_restaurant_username"),
    ]

    operations = [
        migrations.RenameField(
            model_name="user",
            old_name="active",
            new_name="is_active",
        ),
        migrations.AlterField(
            model_name="user",
            name="is_active",
            field=models.BooleanField(
                db_index=True,
                default=True,
                help_text="False = soft-deleted / deactivated. Set True in Django admin to recover.",
            ),
        ),
    ]
