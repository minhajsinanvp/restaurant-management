"""Yearly paid plan (ops-admin.md § Yearly plan, 2026-10-31).

Adds ``Tenant.active_since`` / ``paid_until``. Every active cafe shop loses its leftover
``trial_ends_at`` (an active shop showed "10d trial left"). A shop made active through the
superadmin (AuditLog ``tenant.status.update`` → ``active``) gets that day as ``active_since``
and one year later as ``paid_until``; one with no such row keeps both empty.
"""
from datetime import date
from zoneinfo import ZoneInfo

from django.db import migrations, models

PLATFORM_SLUGS = ("platform", "danvelo")


def _add_one_year(d: date) -> date:
    try:
        return d.replace(year=d.year + 1)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + 1, day=28)


def backfill(apps, schema_editor):
    Tenant = apps.get_model("core", "Tenant")
    AuditLog = apps.get_model("audit", "AuditLog")
    for tenant in Tenant.objects.filter(status="active").exclude(slug__in=PLATFORM_SLUGS):
        fields = []
        if tenant.trial_ends_at is not None:
            tenant.trial_ends_at = None
            fields.append("trial_ends_at")
        row = (
            AuditLog.objects.filter(
                tenant_id=tenant.id, action="tenant.status.update", payload__after="active"
            )
            .order_by("-created_at")
            .first()
        )
        if row is not None and tenant.paid_until is None:
            try:
                tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
            except Exception:
                tz = ZoneInfo("Asia/Kolkata")
            day = row.created_at.astimezone(tz).date()
            tenant.active_since = day
            tenant.paid_until = _add_one_year(day)
            fields += ["active_since", "paid_until"]
        if fields:
            tenant.save(update_fields=fields)


class Migration(migrations.Migration):

    dependencies = [
        ("audit", "0003_auditlog_audit_log_created_at_idx"),
        ("core", "0036_demo_activity"),
    ]

    operations = [
        migrations.AddField(
            model_name="tenant",
            name="active_since",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="tenant",
            name="paid_until",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
