from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0012_shopenquiry"),
    ]

    operations = [
        migrations.AlterField(
            model_name="shopenquiry",
            name="email",
            field=models.EmailField(blank=True, default="", max_length=254),
        ),
        migrations.AlterField(
            model_name="shopenquiry",
            name="phone",
            field=models.CharField(max_length=32),
        ),
    ]
