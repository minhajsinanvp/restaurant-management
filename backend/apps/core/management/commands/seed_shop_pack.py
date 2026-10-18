"""Load a client's menu + public page pack onto one shop (shop-page.md § Seed packs)."""
from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core.models import Tenant
from apps.core.services import PLATFORM_SLUGS
from apps.core.shop_pack_seed import apply_shop_pack
from apps.core.shop_packs import PACKS


class _DryRun(Exception):
    pass


class Command(BaseCommand):
    help = (
        "Seed a client pack (menu, kitchen notes, public page, blank address fields) on a shop. "
        f"Packs: {', '.join(sorted(PACKS))}."
    )

    def add_arguments(self, parser):
        parser.add_argument("pack", choices=sorted(PACKS), help="Pack name")
        parser.add_argument("--slug", required=True, help="Shop code, e.g. nutmug")
        parser.add_argument(
            "--keep-demo",
            action="store_true",
            help="Do not soft-clear the Kerala demo pack (menu, stock, demo staff) first",
        )
        parser.add_argument(
            "--update",
            action="store_true",
            help="Overwrite the pack's existing items (price, description, variants)",
        )
        parser.add_argument(
            "--overwrite-page",
            action="store_true",
            help="Replace public page settings even if the shop already has some",
        )
        parser.add_argument(
            "--dry-run", action="store_true", help="Show the summary, then roll back"
        )

    def handle(self, *args, **options):
        slug = options["slug"].strip().lower()
        if slug in PLATFORM_SLUGS:
            raise CommandError("Cannot modify the platform tenant")
        tenant = Tenant.objects.filter(slug=slug).first()
        if tenant is None:
            raise CommandError(f"Shop '{slug}' not found")
        pack = PACKS[options["pack"]]

        summary: dict = {}
        try:
            with transaction.atomic():
                summary = apply_shop_pack(
                    tenant,
                    pack,
                    keep_demo=options["keep_demo"],
                    update_existing=options["update"],
                    overwrite_page=options["overwrite_page"],
                )
                if options["dry_run"]:
                    raise _DryRun()
        except _DryRun:
            self.stdout.write(self.style.WARNING("Dry run — nothing saved."))

        self.stdout.write(json.dumps(summary, indent=2, default=str))
        if not options["dry_run"]:
            self.stdout.write(
                self.style.SUCCESS(f"Applied pack '{options['pack']}' ({pack['label']}) to {slug}")
            )
