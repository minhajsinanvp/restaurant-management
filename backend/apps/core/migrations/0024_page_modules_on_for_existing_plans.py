"""Admin pages became plan modules (plan-modules.md § Admin page modules, 2026-10-19).

Every existing plan gets them switched on so no shop loses a page on deploy. A page
that needs a module the plan doesn't have (Reservations → Tables, Bills / Day close →
Billing) is left off. New shops get them from their preset.
"""
from django.db import migrations

# Frozen copy of the keys at the time of this migration (not imported from plan_modules).
PAGE_MODULES = {
    "tables.reservations": "tables.floor",
    "staff.shifts": None,
    "billing.bills": "billing.pos",
    "billing.day_close": "billing.pos",
    "reports.audit": None,
    "settings.shop_profile": None,
    "settings.tax": None,
}


def forwards(apps, schema_editor):
    Plan = apps.get_model("core", "Plan")
    PlanFeature = apps.get_model("core", "PlanFeature")
    for plan in Plan.objects.all():
        enabled = set(
            PlanFeature.objects.filter(plan=plan, enabled=True).values_list("feature_key", flat=True)
        )
        for key, needs in PAGE_MODULES.items():
            if needs and needs not in enabled:
                continue
            PlanFeature.objects.get_or_create(plan=plan, feature_key=key, defaults={"enabled": True})


def backwards(apps, schema_editor):
    PlanFeature = apps.get_model("core", "PlanFeature")
    PlanFeature.objects.filter(feature_key__in=list(PAGE_MODULES)).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0023_tenant_tax_regime_unregistered"),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
