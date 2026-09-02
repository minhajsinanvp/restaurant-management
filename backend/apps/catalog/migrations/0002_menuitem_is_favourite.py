# Generated manually for MenuItem.is_favourite

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="menuitem",
            name="is_favourite",
            field=models.BooleanField(
                default=False,
                help_text="Starred / special item shown in staff Favourites tab",
            ),
        ),
        migrations.AlterModelOptions(
            name="menuitem",
            options={"ordering": ["-is_favourite", "category__sort_order", "name"]},
        ),
    ]
