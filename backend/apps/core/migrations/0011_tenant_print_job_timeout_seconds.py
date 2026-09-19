from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0010_tenant_print_agent_confirmed_at"),
    ]

    operations = [
        migrations.AddField(
            model_name="tenant",
            name="print_job_timeout_seconds",
            field=models.PositiveIntegerField(default=15),
        ),
    ]
