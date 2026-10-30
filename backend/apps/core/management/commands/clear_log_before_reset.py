"""Delete a shop's audit log rows from before its go-live reset (ops-admin.md § Reset a shop
for go-live). For shops reset before the reset also cleared the log (2026-10-30): their test
voids still showed on the dashboard. Bills, orders and every row written after the reset stay;
so do the rows of resets. Dry run by default; ``--yes`` deletes (audited
``tenant.reset.log_cleared``).

    python manage.py clear_log_before_reset mazak
    python manage.py clear_log_before_reset mazak --yes
"""
from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.core.models import Tenant
from apps.core.shop_reset import clear_old_log_before_reset, old_log_before_reset


class Command(BaseCommand):
    help = "Delete one shop's audit log rows from before its go-live reset. Dry run unless --yes."

    def add_arguments(self, parser):
        parser.add_argument("slug", help="Shop code, e.g. mazak")
        parser.add_argument("--yes", action="store_true", help="Delete (without it: only show)")

    def handle(self, *args, **opts):
        slug = opts["slug"].strip().lower()
        tenant = Tenant.objects.filter(slug=slug).first()
        if tenant is None:
            raise CommandError(f"No shop with code {slug}")
        try:
            reset_at, by_action = old_log_before_reset(tenant)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        when = timezone.localtime(reset_at).strftime("%d %b %Y %H:%M")
        total = sum(by_action.values())
        self.stdout.write(f"{tenant.name} ({slug}): reset on {when}")
        self.stdout.write(f"Log rows from before the reset: {total}")
        for action, n in sorted(by_action.items(), key=lambda kv: (-kv[1], kv[0])):
            self.stdout.write(f"  {n:>5}  {action}")
        if not total:
            self.stdout.write("Nothing to delete.")
            return
        if not opts["yes"]:
            self.stdout.write("Dry run: nothing deleted. Add --yes to delete these rows.")
            return
        n = clear_old_log_before_reset(tenant)
        self.stdout.write(self.style.SUCCESS(f"Deleted {n} log rows. Bills and later rows kept."))
