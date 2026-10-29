"""Shop-by-shop report before moving live shops to presets (plan-modules.md § Moving live
shops to presets). Read-only: safe on production.

    python manage.py modules_preset_report
    python manage.py modules_preset_report --shop democafe
    python manage.py modules_preset_report --json
"""
from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.core.module_report import build_report, render_text, shop_tenants
from apps.core.services import PLATFORM_SLUGS


class Command(BaseCommand):
    help = (
        "Read-only report: each shop's switches now, the smallest preset that keeps them "
        "all, what it would gain, behaviour flags and modules in use but switched off."
    )

    def add_arguments(self, parser):
        parser.add_argument("--shop", default="", help="Only this shop code, e.g. democafe")
        parser.add_argument(
            "--json", action="store_true", help="Machine-readable output (same data)"
        )

    def handle(self, *args, **options):
        slug = (options["shop"] or "").strip().lower() or None
        if slug and slug in PLATFORM_SLUGS:
            raise CommandError("The platform tenant is not a shop")
        # The whole report runs in a read-only transaction that is rolled back: the
        # database itself refuses any write (Postgres), so this is safe on production.
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
            if slug and not shop_tenants(slug).exists():
                raise CommandError(f"Shop '{slug}' not found")
            report = build_report(slug)
            transaction.set_rollback(True)
        if options["json"]:
            self.stdout.write(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            self.stdout.write(render_text(report), ending="")
