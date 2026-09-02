# Generated manually for staff duty

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_remove_user_active_user_is_active"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="duty",
            field=models.CharField(
                choices=[
                    ("FLOOR", "Floor"),
                    ("SERVER", "Server"),
                    ("KITCHEN", "Kitchen"),
                ],
                default="FLOOR",
                help_text="FLOOR = take orders; SERVER = Taken/Served; KITCHEN = kitchen tickets only",
                max_length=16,
            ),
        ),
    ]
