"""Load Kerala cafe demo data onto a shop (idempotent)."""
from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.core.demo_seed import seed_kerala_cafe
from apps.core.models import Tenant
from apps.core.services import PLATFORM_SLUGS


class Command(BaseCommand):
    help = "Seed Kerala menu, tables, stock, and demo staff for a shop."

    def add_arguments(self, parser):
        parser.add_argument("--slug", required=True, help="Shop code, e.g. big-day-cafe")

    def handle(self, *args, **options):
        slug = options["slug"].strip().lower()
        if slug in PLATFORM_SLUGS:
            raise CommandError("Cannot seed the platform tenant")
        tenant = Tenant.objects.filter(slug=slug).first()
        if tenant is None:
            raise CommandError(f"Shop '{slug}' not found")
        summary = seed_kerala_cafe(tenant)
        self.stdout.write(self.style.SUCCESS(f"Seeded {slug}: {summary}"))
        self.stdout.write(
            "Demo staff password for cashier/kitchen/waiter: pass12345\n"
            f"  cashier@{slug}.test  kitchen@{slug}.test  waiter@{slug}.test"
        )
