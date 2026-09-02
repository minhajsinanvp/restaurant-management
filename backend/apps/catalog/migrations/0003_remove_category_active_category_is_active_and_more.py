from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0002_menuitem_is_favourite"),
    ]

    operations = [
        migrations.RenameField(
            model_name="category",
            old_name="active",
            new_name="is_active",
        ),
        migrations.AlterField(
            model_name="category",
            name="is_active",
            field=models.BooleanField(
                db_index=True,
                default=True,
                help_text="False = soft-deleted. Set True in Django admin to recover.",
            ),
        ),
        migrations.AddField(
            model_name="menuitem",
            name="is_active",
            field=models.BooleanField(
                db_index=True,
                default=True,
                help_text="False = soft-deleted. Set True in Django admin to recover.",
            ),
        ),
        migrations.AlterField(
            model_name="menuitem",
            name="available",
            field=models.BooleanField(
                default=True,
                help_text="Day-to-day 86 / available for ordering (separate from soft-delete is_active)",
            ),
        ),
    ]
