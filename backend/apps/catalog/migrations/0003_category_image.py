# Generated manually — Category.image (optional)

from django.db import migrations, models

import apps.catalog.models


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0002_menuitem_tax_profile"),
    ]

    operations = [
        migrations.AddField(
            model_name="category",
            name="image",
            field=models.ImageField(
                blank=True,
                max_length=512,
                null=True,
                upload_to=apps.catalog.models.category_image_upload_to,
            ),
        ),
    ]
