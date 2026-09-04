from django.db import migrations, models


def kitchen_to_floor(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    User.objects.filter(duty="KITCHEN").update(duty="FLOOR")


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0004_user_duty"),
    ]

    operations = [
        migrations.RunPython(kitchen_to_floor, noop),
        migrations.AlterField(
            model_name="user",
            name="duty",
            field=models.CharField(
                choices=[
                    ("FLOOR", "Floor"),
                    ("SERVER", "Server"),
                    ("KITCHEN", "Kitchen (legacy)"),
                ],
                default="FLOOR",
                help_text="FLOOR = take orders; SERVER = Served/Unserved (kitchen duty retired)",
                max_length=16,
            ),
        ),
    ]
