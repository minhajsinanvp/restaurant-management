from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0013_shopenquiry_phone_required_email_optional"),
    ]

    operations = [
        migrations.AddField(
            model_name="tenant",
            name="waiters_can_bill",
            field=models.BooleanField(default=True),
        ),
    ]
