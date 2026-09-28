# Generated manually — MenuItem.image (optional)

from django.db import migrations, models

import apps.catalog.models


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0003_category_image"),
    ]

    operations = [
        migrations.AddField(
            model_name="menuitem",
            name="image",
            field=models.ImageField(
                blank=True,
                max_length=512,
                null=True,
                upload_to=apps.catalog.models.menu_item_image_upload_to,
            ),
        ),
    ]
