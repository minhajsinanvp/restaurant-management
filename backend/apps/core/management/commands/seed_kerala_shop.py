"""Load or clear Kerala cafe demo data on a shop."""
from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.core.demo_seed import clear_kerala_cafe, seed_kerala_cafe
from apps.core.models import Tenant
from apps.core.services import PLATFORM_SLUGS


class Command(BaseCommand):
    help = (
        "Seed or clear the Kerala demo pack (categories, menu + prices/variants/images, "
        "inventory recipes, tables, stock, demo staff) for one shop."
    )

    def add_arguments(self, parser):
        parser.add_argument("--slug", required=True, help="Shop code, e.g. big-day-cafe")
        parser.add_argument(
            "--clear",
            action="store_true",
            help="Soft-clear the Kerala demo pack instead of seeding",
        )

    def handle(self, *args, **options):
        slug = options["slug"].strip().lower()
        if slug in PLATFORM_SLUGS:
            raise CommandError("Cannot modify the platform tenant")
        tenant = Tenant.objects.filter(slug=slug).first()
        if tenant is None:
            raise CommandError(f"Shop '{slug}' not found")

        if options["clear"]:
            summary = clear_kerala_cafe(tenant)
            self.stdout.write(self.style.SUCCESS(f"Cleared Kerala demo on {slug}: {summary}"))
            return

        summary = seed_kerala_cafe(tenant)
        self.stdout.write(self.style.SUCCESS(f"Seeded {slug}: {summary}"))
        self.stdout.write(
            "Demo staff password for cashier/kitchen/waiter: pass12345\n"
            f"  cashier@{slug}.test  kitchen@{slug}.test  waiter@{slug}.test"
        )
