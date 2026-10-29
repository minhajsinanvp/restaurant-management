"""Seed a demo cafe for local POS: tenant, feature flag, floor tables, demo modifiers,
demo kitchen notes."""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.core.models import PlanFeature, Tenant
from apps.core.plan_modules import ALL_MODULE_KEYS
from apps.core.services import DEFAULT_TRIAL_DAYS, provision_trial_tenant, set_tenant_trial_days
from apps.tables.models import Table
from apps.tables.services import create_table


#: The demo shows every module except Printers and Attendance machine (off until a print
#: app / device is set up).
DEMO_OFF = ("hardware.print", "hr.biometric")


class Command(BaseCommand):
    help = "Create democafe tenant + sample tables for POS (idempotent)."

    def handle(self, *args, **options):
        slug = "democafe"
        tenant = Tenant.objects.filter(slug=slug).first()
        if tenant is None:
            tenant = provision_trial_tenant(
                slug=slug,
                name="Demo Cafe",
                owner_email="owner@democafe.test",
                owner_username="owner",
                password="pass12345",
                features={k for k in ALL_MODULE_KEYS if k not in DEMO_OFF},
            )
            self.stdout.write(self.style.SUCCESS(f"Created tenant {slug}"))
        else:
            self.stdout.write(f"Tenant {slug} already exists")
            # A lapsed trial is read-only (tenant-lifecycle.md); keep the demo usable.
            lapsed = tenant.trial_ends_at is None or tenant.trial_ends_at <= timezone.now()
            if tenant.status in (Tenant.Status.TRIAL, Tenant.Status.EXPIRED) and lapsed:
                set_tenant_trial_days(tenant, DEFAULT_TRIAL_DAYS)
                self.stdout.write(f"Extended {slug} trial by {DEFAULT_TRIAL_DAYS} days")

        # Keys added to the catalog later; get_or_create never flips a switch the demo shop
        # already has (plan-modules.md).
        for key in ALL_MODULE_KEYS:
            PlanFeature.objects.get_or_create(
                plan=tenant.plan, feature_key=key, defaults={"enabled": key not in DEMO_OFF}
            )

        from apps.core.branch_services import ensure_default_branch
        from apps.core.tax_services import seed_tax_profiles

        ensure_default_branch(tenant=tenant)
        seed_tax_profiles(tenant)

        codes = [
            ("T1", "Window 1", 2),
            ("T2", "Window 2", 2),
            ("T3", "Hall 3", 4),
            ("T4", "Hall 4", 4),
            ("T5", "Family 5", 6),
            ("T6", "Family 6", 6),
            ("T7", "Patio 7", 4),
            ("T8", "Patio 8", 4),
        ]
        if not tenant.has_feature("tables.floor"):
            codes = []  # plan-modules.md: demo tables only while Tables is on
        created = 0
        for i, (code, name, capacity) in enumerate(codes):
            if Table.objects.for_tenant(tenant).filter(code=code).exists():
                continue
            create_table(
                tenant=tenant, code=code, name=name, capacity=capacity, sort_order=i
            )
            created += 1

        # Demo modifiers (modifiers.md § Demo seed) — idempotent.
        from apps.core.demo_seed import seed_demo_modifiers

        mods = seed_demo_modifiers(tenant)

        # Demo preset kitchen notes (kitchen-notes.md § Demo seed) — idempotent.
        from apps.core.demo_seed import seed_demo_kitchen_notes

        notes = seed_demo_kitchen_notes(tenant)

        # Demo per-item packing charges (packing-charge.md) — idempotent; the shop switch
        # packing_charge_enabled stays off until the owner turns it on.
        from apps.core.demo_seed import seed_demo_packing_charges

        packing = seed_demo_packing_charges(tenant)

        self.stdout.write(
            self.style.SUCCESS(
                f"POS demo ready. tables_added={created} "
                f"modifier_groups_added={mods['modifier_groups_added']} "
                f"modifier_links_added={mods['modifier_links_added']} "
                f"kitchen_notes_added={notes['kitchen_notes_added']} "
                f"packing_charges_set={packing['packing_charges_set']}\n"
                f"  slug={slug}\n"
                f"  username=owner\n"
                f"  email=owner@democafe.test\n"
                f"  password=pass12345"
            )
        )
