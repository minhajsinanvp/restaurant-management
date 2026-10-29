"""Move named shops to a preset, after the owner approved ``modules_preset_report``
(plan-modules.md § Moving live shops to presets).

Changes ONLY the shops named on the command line, through the same service as the
superadmin Modules tab (``change_tenant_features``): same stop-first checks, core switches
need ``--confirm-core-off``, AuditLog ``plan.modules.update`` with no actor and
``reason: "modules_apply_presets"``. Dry run by default; ``--yes`` saves.

    python manage.py modules_apply_presets --set democafe=restaurant --set teashop=counter
    python manage.py modules_apply_presets --set democafe=restaurant --add democafe=inventory.stock
    python manage.py modules_apply_presets --set democafe=restaurant --yes
"""
from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.core.models import Tenant
from apps.core.plan_modules import (
    MODULE_BY_KEY,
    PRESET_CUSTOM,
    PRESETS,
    apply_toggle,
    describe_preset,
    features_for_preset,
    normalize_preset,
    ordered,
    resolve_features,
)
from apps.core.services import (
    PLATFORM_SLUGS,
    CoreConfirmRequired,
    ModuleChangeBlocked,
    change_tenant_features,
    list_tenant_feature_keys,
    preview_tenant_features,
)

REASON = "modules_apply_presets"


def _pair(raw: str, flag: str) -> tuple[str, str]:
    slug, sep, value = (raw or "").partition("=")
    slug, value = slug.strip().lower(), value.strip()
    if not sep or not slug or not value:
        raise CommandError(f"{flag} expects <shop>=<value>, got '{raw}'")
    return slug, value


def _labels(keys) -> str:
    return ", ".join(MODULE_BY_KEY[k].label for k in ordered(keys)) or "-"


class Command(BaseCommand):
    help = (
        "Set named shops to a preset (and optional extra switches). Dry run unless --yes. "
        "Shops not named are never touched."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--set",
            action="append",
            default=[],
            metavar="SHOP=PRESET",
            help="Preset for one shop: basic, counter, restaurant or everything (repeatable)",
        )
        parser.add_argument(
            "--add",
            action="append",
            default=[],
            metavar="SHOP=KEY",
            help="Also turn this switch on, e.g. democafe=inventory.stock (repeatable)",
        )
        parser.add_argument(
            "--remove",
            action="append",
            default=[],
            metavar="SHOP=KEY",
            help="Also turn this switch off, e.g. democafe=reports.audit (repeatable)",
        )
        parser.add_argument(
            "--confirm-core-off",
            action="store_true",
            help="Allow a core switch (Menu, POS billing, Tax…) to turn off",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show before -> after and save nothing (the default)",
        )
        parser.add_argument("--yes", action="store_true", help="Save the changes")

    # --- parsing ----------------------------------------------------------------------

    def _requests(self, options) -> dict[str, dict]:
        """slug → {preset, add[], remove[]}, in the order shops were named."""
        reqs: dict[str, dict] = {}

        def req(slug: str) -> dict:
            return reqs.setdefault(slug, {"preset": None, "add": [], "remove": []})

        for raw in options["set"]:
            slug, value = _pair(raw, "--set")
            try:
                code = normalize_preset(value)
            except ValueError:
                code = ""
            if code not in PRESETS or code == PRESET_CUSTOM:
                raise CommandError(
                    f"Unknown preset '{value}' for {slug}: use "
                    f"{', '.join(sorted(PRESETS))}"
                )
            r = req(slug)
            if r["preset"] and r["preset"] != code:
                raise CommandError(f"Two different presets for {slug}")
            r["preset"] = code
        for flag, field in (("--add", "add"), ("--remove", "remove")):
            for raw in options[field]:
                slug, key = _pair(raw, flag)
                if key not in MODULE_BY_KEY:
                    raise CommandError(f"Unknown switch '{key}' for {slug} ({flag})")
                if key not in req(slug)[field]:
                    req(slug)[field].append(key)
        for slug, r in reqs.items():
            both = set(r["add"]) & set(r["remove"])
            if both:
                raise CommandError(f"{slug}: {', '.join(sorted(both))} is in both --add and --remove")
        if not reqs:
            raise CommandError("Name at least one shop with --set, --add or --remove")
        return reqs

    def _tenants(self, slugs) -> dict[str, Tenant]:
        bad = [s for s in slugs if s in PLATFORM_SLUGS]
        if bad:
            raise CommandError(f"Not a shop: {', '.join(bad)}")
        found = {t.slug: t for t in Tenant.objects.filter(slug__in=list(slugs))}
        missing = [s for s in slugs if s not in found]
        if missing:
            raise CommandError(f"Shop not found: {', '.join(missing)}")
        return found

    @staticmethod
    def _after(before: set[str], r: dict) -> set[str]:
        after = features_for_preset(r["preset"]) if r["preset"] else set(before)
        for key in r["add"]:
            after = apply_toggle(after, key, True)
        for key in r["remove"]:
            after = apply_toggle(after, key, False)
        return resolve_features(after)

    def _plan(self, tenant: Tenant, r: dict) -> dict:
        before = set(list_tenant_feature_keys(tenant))
        after = self._after(before, r)
        preview = preview_tenant_features(tenant, after)  # reads only
        return {
            "tenant": tenant,
            "before": before,
            "after": after,
            "preview": preview,
            "changed": bool(preview["turn_on"] or preview["turn_off"]),
        }

    # --- run --------------------------------------------------------------------------

    def handle(self, *args, **options):
        if options["yes"] and options["dry_run"]:
            raise CommandError("Pick one: --dry-run or --yes")
        write = bool(options["yes"])
        confirm_core = bool(options["confirm_core_off"])
        reqs = self._requests(options)

        # Planning (and the whole dry run) reads only: a read-only transaction, rolled back.
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
            tenants = self._tenants(reqs)
            plans = [self._plan(tenants[slug], r) for slug, r in reqs.items()]
            transaction.set_rollback(True)

        problems: list[str] = []
        for p in plans:
            self._print_plan(p)
            slug, preview = p["tenant"].slug, p["preview"]
            for b in preview["blockers"]:
                problems.append(f"{slug}: {MODULE_BY_KEY[b['key']].label}: {b['message']}")
            if preview["core_off"] and not confirm_core:
                problems.append(
                    f"{slug}: turns off core {_labels(preview['core_off'])}; "
                    "add --confirm-core-off to allow it"
                )

        if problems:
            self.stdout.write("")
            self.stdout.write("Refused, fix these first:")
            for line in problems:
                self.stdout.write(f"  - {line}")
            raise CommandError(
                f"{len(problems)} {'problem' if len(problems) == 1 else 'problems'}; "
                "nothing was changed"
            )

        to_change = [p for p in plans if p["changed"]]
        if not write:
            self.stdout.write("")
            self.stdout.write(
                f"Dry run: nothing saved. {len(to_change)} of {len(plans)} "
                f"{'shop' if len(plans) == 1 else 'shops'} would change. Add --yes to save."
            )
            return

        # All named shops in one transaction: a blocker that appears meanwhile (e.g. a
        # table ticket opened) refuses the whole run, so no shop is left half-moved.
        try:
            with transaction.atomic():
                for p in to_change:
                    change_tenant_features(
                        p["tenant"],
                        p["after"],
                        confirm_core_off=confirm_core,
                        actor=None,
                        reason=REASON,
                    )
        except ModuleChangeBlocked as exc:
            raise CommandError(f"Refused, nothing was changed: {exc}") from exc
        except CoreConfirmRequired as exc:
            raise CommandError(f"Refused, nothing was changed: {exc}") from exc
        self.stdout.write("")
        self.stdout.write(
            f"Saved: {len(to_change)} {'shop' if len(to_change) == 1 else 'shops'} changed "
            f"(audit: plan.modules.update, reason {REASON})."
        )

    def _print_plan(self, p: dict) -> None:
        t, preview = p["tenant"], p["preview"]
        before_d = describe_preset(p["before"])
        after_d = describe_preset(p["after"])
        self.stdout.write("=" * 72)
        self.stdout.write(f"{t.slug}  |  {t.name}")
        self.stdout.write(
            f"  Before   {before_d['label']} ({len(p['before'])} of {len(MODULE_BY_KEY)})"
        )
        self.stdout.write(
            f"  After    {after_d['label']} ({len(p['after'])} of {len(MODULE_BY_KEY)})"
        )
        if not p["changed"]:
            self.stdout.write("  No change")
            return
        if preview["turn_on"]:
            self.stdout.write(f"  Turns on {_labels(preview['turn_on'])}")
        if preview["turn_off"]:
            self.stdout.write(f"  Turns off {_labels(preview['turn_off'])}")
        for note in preview["notes"]:
            self.stdout.write(f"  Note     {MODULE_BY_KEY[note['key']].label}: {note['message']}")
        for b in preview["blockers"]:
            self.stdout.write(f"  STOP     {MODULE_BY_KEY[b['key']].label}: {b['message']}")
        if preview["core_off"]:
            self.stdout.write(f"  CORE OFF {_labels(preview['core_off'])}")

