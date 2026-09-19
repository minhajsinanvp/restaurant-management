from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0009_tenant_print_agent_token"),
    ]

    operations = [
        migrations.AddField(
            model_name="tenant",
            name="print_agent_confirmed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
