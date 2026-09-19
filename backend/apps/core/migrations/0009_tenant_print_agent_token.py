import secrets

from django.db import migrations, models


def mint_tokens(apps, schema_editor):
    Tenant = apps.get_model("core", "Tenant")
    used: set[str] = set()
    for tenant in Tenant.objects.all().iterator():
        if tenant.print_agent_token:
            used.add(tenant.print_agent_token)
            continue
        while True:
            key = secrets.token_hex(32)
            if key not in used:
                used.add(key)
                break
        tenant.print_agent_token = key
        tenant.save(update_fields=["print_agent_token"])


def unmint(apps, schema_editor):
    Tenant = apps.get_model("core", "Tenant")
    Tenant.objects.all().update(print_agent_token=None)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0008_user_login_name"),
    ]

    operations = [
        migrations.AddField(
            model_name="tenant",
            name="print_agent_token",
            field=models.CharField(
                blank=True,
                db_index=True,
                max_length=64,
                null=True,
                unique=True,
            ),
        ),
        migrations.RunPython(mint_tokens, unmint),
    ]
