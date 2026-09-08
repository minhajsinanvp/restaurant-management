# Generated manually — MenuItem.tax_profile

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0001_initial"),
        ("core", "0003_taxprofile"),
    ]

    operations = [
        migrations.AddField(
            model_name="menuitem",
            name="tax_profile",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="menu_items",
                to="core.taxprofile",
            ),
        ),
    ]
