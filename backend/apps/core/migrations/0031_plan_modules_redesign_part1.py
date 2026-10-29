"""Module switches redesign, part 1 (plan-modules.md § Moving live shops to presets,
2026-10-29). Safe: no shop loses a screen.

1. Every plan gets the six new keys, on wherever that screen was visible before:
   - Menu, Staff, Reports: on for every plan (always-on pages until now).
   - Purchasing, Waste: on where Stock is on (they were Stock pages).
   - Transfers: on where Stock and Branches are on.
2. ``settings.tax`` on for every plan: Tax off now means "no GST on bills", and every live
   shop charges GST today.
3. A cafe with no plan (every module off server-side, but the web failed open and showed
   everything) gets its own ``shop_<slug>`` plan with what it effectively had: the old
   "small" preset, the always-visible pages and the page modules every shop got in 0024.

Reverse deletes the six new-key rows; Tax and the new plans stay.
"""
from django.db import migrations

# Frozen copies (not imported from plan_modules).
NEW_KEYS = (
    "catalog.menu",
    "core.staff",
    "reports.sales",
    "inventory.purchasing",
    "inventory.waste",
    "inventory.transfers",
)
ALL_KEYS = (
    "catalog.menu",
    "billing.pos",
    "billing.bills",
    "reports.sales",
    "core.staff",
    "settings.shop_profile",
    "settings.tax",
    "tables.floor",
    "tables.reservations",
    "orders.kds",
    "hardware.print",
    "billing.day_close",
    "inventory.stock",
    "inventory.purchasing",
    "inventory.waste",
    "inventory.transfers",
    "staff.shifts",
    "hr.biometric",
    "tenant.branches",
    "reports.audit",
)
# Old "small" preset + always-visible pages (menu, staff, reports, tax) + 0024's page modules.
PLANLESS_ON = frozenset(
    {
        "billing.pos",
        "orders.kds",
        "tables.floor",
        "hardware.print",
        "catalog.menu",
        "core.staff",
        "reports.sales",
        "settings.tax",
        "tables.reservations",
        "staff.shifts",
        "billing.bills",
        "billing.day_close",
        "reports.audit",
        "settings.shop_profile",
    }
)
PLATFORM_SLUGS = ("platform", "danvelo")


def new_key_values(enabled: set[str]) -> dict[str, bool]:
    stock = "inventory.stock" in enabled
    return {
        "catalog.menu": True,
        "core.staff": True,
        "reports.sales": True,
        "inventory.purchasing": stock,
        "inventory.waste": stock,
        "inventory.transfers": stock and "tenant.branches" in enabled,
        "settings.tax": True,
    }


def forwards(apps, schema_editor):
    Plan = apps.get_model("core", "Plan")
    PlanFeature = apps.get_model("core", "PlanFeature")
    Tenant = apps.get_model("core", "Tenant")

    for plan in Plan.objects.all():
        enabled = set(
            PlanFeature.objects.filter(plan=plan, enabled=True).values_list(
                "feature_key", flat=True
            )
        )
        for key, on in new_key_values(enabled).items():
            PlanFeature.objects.update_or_create(
                plan=plan, feature_key=key, defaults={"enabled": on}
            )

    for tenant in Tenant.objects.filter(plan__isnull=True).exclude(slug__in=PLATFORM_SLUGS):
        plan, _ = Plan.objects.get_or_create(
            code=f"shop_{tenant.slug}"[:64], defaults={"name": f"{tenant.name} plan"}
        )
        for key in ALL_KEYS:
            PlanFeature.objects.update_or_create(
                plan=plan, feature_key=key, defaults={"enabled": key in PLANLESS_ON}
            )
        tenant.plan = plan
        tenant.save(update_fields=["plan"])


def backwards(apps, schema_editor):
    PlanFeature = apps.get_model("core", "PlanFeature")
    PlanFeature.objects.filter(feature_key__in=NEW_KEYS).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0030_shop_data_clear"),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
