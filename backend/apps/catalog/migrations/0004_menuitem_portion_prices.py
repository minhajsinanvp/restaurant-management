from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0003_remove_category_active_category_is_active_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="menuitem",
            name="price_half",
            field=models.IntegerField(
                blank=True,
                help_text="Half plate price (₹). Leave blank if not offered.",
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="menuitem",
            name="price_quarter",
            field=models.IntegerField(
                blank=True,
                help_text="Quarter plate price (₹). Leave blank if not offered.",
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="menuitem",
            name="price_three_quarter",
            field=models.IntegerField(
                blank=True,
                help_text="Three-quarter plate price (₹). Leave blank if not offered.",
                null=True,
            ),
        ),
        migrations.AlterField(
            model_name="menuitem",
            name="price",
            field=models.IntegerField(help_text="Full plate price (₹)"),
        ),
    ]
