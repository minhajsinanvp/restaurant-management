"""Slip timeout 15 s → 5 s (print-jobs.md § Timeout, 2026-10-30): a slip no print app took
within 5 s fails and never prints late; the cashier reprints. Shops still on the old
default 15 move to 5; a value support set on purpose (e.g. 30) stays."""

from django.db import migrations, models


def to_five(apps, schema_editor):
    Tenant = apps.get_model("core", "Tenant")
    Tenant.objects.filter(print_job_timeout_seconds=15).update(print_job_timeout_seconds=5)


def back_to_fifteen(apps, schema_editor):
    Tenant = apps.get_model("core", "Tenant")
    Tenant.objects.filter(print_job_timeout_seconds=5).update(print_job_timeout_seconds=15)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0033_tenant_bill_waiter_name"),
    ]

    operations = [
        migrations.AlterField(
            model_name="tenant",
            name="print_job_timeout_seconds",
            field=models.PositiveIntegerField(default=5),
        ),
        migrations.RunPython(to_five, back_to_fifteen),
    ]
