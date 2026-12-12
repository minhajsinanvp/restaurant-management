"""Module switches slice 5 (plan-modules.md § Moving live shops to presets): the read-only
``modules_preset_report`` and the explicit ``modules_apply_presets``."""
from __future__ import annotations

import io
import json
from datetime import timedelta
from decimal import Decimal

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.core.models import Branch, PlanFeature, Tenant, User
from apps.core.module_report import build_report, proposed_preset, shop_report
from apps.core.plan_modules import PRESETS
from apps.core.services import (
    ensure_platform_tenant,
    list_tenant_feature_keys,
    provision_trial_tenant,
    set_tenant_features,
)

BASIC = set(PRESETS["basic"])
COUNTER = set(PRESETS["counter"])
RESTAURANT = set(PRESETS["restaurant"])
EVERYTHING = set(PRESETS["everything"])


def make_shop(slug: str, features: set[str]) -> Tenant:
    tenant = provision_trial_tenant(
        slug=slug,
        name=f"{slug} cafe",
        owner_email=f"owner@{slug}.test",
        password="pass12345",
        preset="basic",
        seed_demo=False,
    )
    set_tenant_features(tenant, features)
    tenant.refresh_from_db()
    return tenant


def report(*args) -> str:
    out = io.StringIO()
    call_command("modules_preset_report", *args, stdout=out)
    return out.getvalue()


def apply(*args) -> str:
    out = io.StringIO()
    call_command("modules_apply_presets", *args, stdout=out)
    return out.getvalue()


def recently(**kw):
    return timezone.now() - timedelta(**(kw or {"days": 2}))


# --- preset choice ----------------------------------------------------------------------


class ProposedPresetTests(TestCase):
    def test_exact_presets_keep_as_is(self):
        for code in ("basic", "counter", "restaurant", "everything"):
            p = proposed_preset(PRESETS[code])
            self.assertEqual((p["preset"], p["keep"], p["gains"]), (code, True, []), code)

    def test_smallest_superset(self):
        p = proposed_preset(BASIC - {"settings.tax"})
        self.assertEqual((p["preset"], p["keep"], p["gains"]), ("basic", False, ["settings.tax"]))
        p = proposed_preset(BASIC | {"staff.shifts"})
        self.assertEqual(p["preset"], "counter")
        self.assertEqual(p["gains"], ["hardware.print", "billing.day_close", "reports.audit"])
        p = proposed_preset(BASIC | {"tables.floor"})
        self.assertEqual(p["preset"], "restaurant")
        self.assertEqual(p["gains"], ["orders.kds", "hardware.print", "billing.day_close"])

    def test_tie_goes_to_restaurant_unless_counter_turns_on_more_in_use(self):
        shared = BASIC | {"hardware.print", "billing.day_close"}
        p = proposed_preset(shared)
        self.assertEqual(p["preset"], "restaurant")
        self.assertEqual(p["also_fits"], [{"preset": "counter", "gains": ["staff.shifts", "reports.audit"]}])
        p = proposed_preset(shared, prefer=["staff.shifts"])
        self.assertEqual(p["preset"], "counter")
        self.assertEqual(p["also_fits"][0]["preset"], "restaurant")

    def test_everything_fallback_with_closest(self):
        p = proposed_preset(RESTAURANT | {"staff.shifts"})
        self.assertEqual(p["preset"], "everything")
        self.assertFalse(p["keep"])
        self.assertEqual(p["closest"], {"preset": "restaurant", "outside": ["staff.shifts"]})
        self.assertNotIn("staff.shifts", p["gains"])
        self.assertIn("inventory.stock", p["gains"])
        # Everything except one switch still moves to Everything (nobody loses a switch).
        p = proposed_preset(EVERYTHING - {"hr.biometric"})
        self.assertEqual((p["preset"], p["gains"]), ("everything", ["hr.biometric"]))


# --- report -----------------------------------------------------------------------------


class ReportTests(TestCase):
    def setUp(self):
        self.platform = ensure_platform_tenant()

    def row(self, tenant) -> dict:
        tenant.refresh_from_db()
        return shop_report(tenant)

    def test_classification_and_recommended(self):
        keep = make_shop("r-keep", COUNTER)
        to_rest = make_shop("r-rest", BASIC | {"tables.floor"})
        to_all = make_shop("r-all", RESTAURANT | {"staff.shifts"})
        data = build_report()
        rows = {r["slug"]: r for r in data["shops"]}
        self.assertEqual(set(rows), {"r-keep", "r-rest", "r-all"})  # platform left out
        self.assertEqual(rows["r-keep"]["recommended"], "keep as is (Counter shop)")
        self.assertIsNone(rows["r-keep"]["set_arg"])
        self.assertEqual(rows["r-rest"]["proposed"], "restaurant")
        self.assertTrue(
            rows["r-rest"]["recommended"].startswith(
                "move to restaurant (+3: Kitchen screen, Printers, Day close)"
            )
        )
        self.assertEqual(rows["r-all"]["proposed"], "everything")
        self.assertIn("Everything only because of Shifts", rows["r-all"]["recommended"])
        self.assertIn("check flags", rows["r-all"]["recommended"])
        self.assertEqual(rows["r-all"]["current_label"], "Restaurant + 1 extra")
        self.assertEqual(rows["r-all"]["current_count"], 12)
        s = data["summary"]
        self.assertEqual(s["keep"], ["r-keep"])
        self.assertEqual(s["move"], {"restaurant": ["r-rest"], "everything": ["r-all"]})
        self.assertEqual(
            s["apply_command"],
            "python manage.py modules_apply_presets --set r-all=everything --set r-rest=restaurant",
        )
        for t in (keep, to_rest, to_all):
            self.assertTrue(Tenant.objects.filter(pk=t.pk).exists())

    def test_core_off_shown(self):
        tenant = make_shop("r-core", BASIC - {"billing.bills"})
        row = self.row(tenant)
        self.assertEqual(row["core_off"], ["billing.bills"])
        self.assertEqual((row["proposed"], row["gains"]), ("basic", ["billing.bills"]))
        self.assertIn("core switches OFF: Bills and refunds", report("--shop", "r-core"))

    def test_last_bill_days(self):
        from apps.billing.models import Invoice

        tenant = make_shop("r-bill", BASIC)
        self.assertIsNone(self.row(tenant)["days_since_last_bill"])
        Invoice.objects.create(
            tenant=tenant, number="B-1", status=Invoice.Status.CLOSED, closed_at=recently(days=3)
        )
        self.assertEqual(self.row(tenant)["days_since_last_bill"], 3)


class BehaviourFlagTests(TestCase):
    def flags(self, tenant) -> dict:
        tenant.refresh_from_db()
        return {f["key"]: f for f in shop_report(tenant)["flags"]}

    def test_flags_only_for_behaviour_gains(self):
        tenant = make_shop("f-all", BASIC | {"staff.shifts"})  # → counter
        self.assertEqual(set(self.flags(tenant)), {"hardware.print"})
        tenant = make_shop("f-big", BASIC | {"tables.reservations"})  # → everything
        self.assertEqual(
            set(self.flags(tenant)),
            {"hardware.print", "inventory.stock", "hr.biometric", "tenant.branches"},
        )

    def test_stock_flag_counts_recipe_items(self):
        from apps.catalog.models import Category, MenuItem
        from apps.inventory.models import StockItem
        from apps.production.models import ProductionRecipeLine

        tenant = make_shop("f-stock", RESTAURANT | {"staff.shifts"})
        self.assertIn("no recipes yet", self.flags(tenant)["inventory.stock"]["message"])
        cat = Category.objects.create(tenant=tenant, name="Tea", slug="tea")
        item = MenuItem.objects.create(
            tenant=tenant, category=cat, name="Tea", slug="tea", base_price=Decimal("15")
        )
        milk = StockItem.objects.create(tenant=tenant, name="Milk", sku="milk")
        sugar = StockItem.objects.create(tenant=tenant, name="Sugar", sku="sugar")
        for stock in (milk, sugar):
            ProductionRecipeLine.objects.create(
                tenant=tenant, menu_item=item, stock_item=stock, qty_min=1, qty_normal=1, qty_max=1
            )
        flag = self.flags(tenant)["inventory.stock"]
        self.assertEqual(flag["count"], 1)  # one menu item, two components
        self.assertIn("1 menu item has a recipe", flag["message"])

    def test_biometric_flag_counts_linked_machines(self):
        from apps.biometric.config import default_profile
        from apps.biometric.models import AttendanceDevice

        tenant = make_shop("f-bio", EVERYTHING - {"hr.biometric"})
        self.assertEqual(self.flags(tenant)["hr.biometric"]["count"], 0)
        AttendanceDevice.objects.create(
            tenant=tenant, serial_number="BIO1", profile=default_profile(),
            status=AttendanceDevice.Status.ACTIVE,
        )
        flag = self.flags(tenant)["hr.biometric"]
        self.assertEqual(flag["count"], 1)
        self.assertIn("1 machine linked", flag["message"])

    def test_branches_flag(self):
        tenant = make_shop("f-br", EVERYTHING - {"tenant.branches", "inventory.transfers"})
        flag = self.flags(tenant)["tenant.branches"]
        self.assertIn("branch limit lifted", flag["message"])
        self.assertEqual(flag["count"], 1)

    def test_tax_flag_depends_on_tax_type(self):
        tenant = make_shop("f-tax", BASIC - {"settings.tax"})
        Tenant.objects.filter(pk=tenant.pk).update(tax_regime=Tenant.TaxRegime.REGULAR)
        self.assertIn("new bills charge GST", self.flags(tenant)["settings.tax"]["message"])
        Tenant.objects.filter(pk=tenant.pk).update(tax_regime=Tenant.TaxRegime.COMPOSITION)
        self.assertIn("bills stay without GST", self.flags(tenant)["settings.tax"]["message"])

    def test_print_flag_counts_print_apps(self):
        from apps.printjobs.models import PrintAgent

        tenant = make_shop("f-print", BASIC | {"staff.shifts"})
        self.assertIn("no print app", self.flags(tenant)["hardware.print"]["message"])
        PrintAgent.objects.create(tenant=tenant, agent_id="counter-1")
        self.assertEqual(self.flags(tenant)["hardware.print"]["count"], 1)


class InUseButOffTests(TestCase):
    def in_use(self, tenant) -> dict:
        tenant.refresh_from_db()
        return {r["key"]: r for r in shop_report(tenant)["in_use_off"]}

    def test_quiet_shop_has_nothing(self):
        self.assertEqual(self.in_use(make_shop("u-quiet", BASIC)), {})

    def test_printers(self):
        from apps.printjobs.models import PrintAgent, PrintJob

        tenant = make_shop("u-print", BASIC)
        agent = PrintAgent.objects.create(tenant=tenant, agent_id="c1", last_seen=recently(days=30))
        self.assertNotIn("hardware.print", self.in_use(tenant))  # seen too long ago
        PrintAgent.objects.filter(pk=agent.pk).update(last_seen=recently())
        row = self.in_use(tenant)["hardware.print"]
        self.assertEqual(row["message"], "1 print app seen in the last 14 days")
        self.assertFalse(row["on_after_move"])  # Basic stays Basic: Printers stays off
        PrintAgent.objects.filter(pk=agent.pk).delete()
        PrintJob.objects.create(tenant=tenant, kind=PrintJob.Kind.KOT)
        self.assertEqual(
            self.in_use(tenant)["hardware.print"]["message"], "1 print job in the last 14 days"
        )

    def test_printers_on_after_move(self):
        from apps.printjobs.models import PrintAgent

        tenant = make_shop("u-print2", BASIC | {"tables.floor"})  # → restaurant has Printers
        PrintAgent.objects.create(tenant=tenant, agent_id="c1", last_seen=recently())
        row = self.in_use(tenant)["hardware.print"]
        self.assertTrue(row["on_after_move"])

    def test_tables(self):
        from apps.orders.models import Order
        from apps.tables.services import create_table

        tenant = make_shop("u-tables", COUNTER)
        table = create_table(tenant=tenant, code="T1", name="T1")
        self.assertEqual(self.in_use(tenant)["tables.floor"]["message"], "1 table set up")
        Order.objects.create(tenant=tenant, number="O-1", table=table, status=Order.Status.OPEN)
        row = self.in_use(tenant)["tables.floor"]
        self.assertEqual(row["message"], "1 order on a table in the last 14 days")
        self.assertFalse(row["on_after_move"])  # counter keeps as is
        out = shop_report(tenant)["recommended"]
        self.assertIn("in use but stays off: Tables", out)
        self.assertIn("--add u-tables=tables.floor", out)

    def test_stock(self):
        from apps.inventory.models import StockItem, StockMovement

        tenant = make_shop("u-stock", RESTAURANT)
        item = StockItem.objects.create(tenant=tenant, name="Milk", sku="milk")
        StockMovement.objects.create(
            tenant=tenant, stock_item=item, kind=StockMovement.Kind.ADJUST,
            qty_delta=Decimal("1"), qty_after=Decimal("1"),
        )
        self.assertEqual(
            self.in_use(tenant)["inventory.stock"]["message"],
            "1 stock movement in the last 14 days",
        )

    def test_shifts(self):
        from apps.core.models import StaffShift

        tenant = make_shop("u-shift", RESTAURANT)
        owner = User.objects.get(tenant=tenant, role=User.Role.OWNER)
        StaffShift.objects.create(tenant=tenant, user=owner, clocked_in_at=recently(days=20))
        self.assertNotIn("staff.shifts", self.in_use(tenant))
        StaffShift.objects.create(tenant=tenant, user=owner, clocked_in_at=recently())
        self.assertEqual(
            self.in_use(tenant)["staff.shifts"]["message"], "1 shift in the last 14 days"
        )

    def test_biometric(self):
        from apps.biometric.config import default_profile
        from apps.biometric.models import AttendanceDevice

        tenant = make_shop("u-bio", COUNTER)
        device = AttendanceDevice.objects.create(
            tenant=tenant, serial_number="BIO2", profile=default_profile(),
            status=AttendanceDevice.Status.ACTIVE, last_seen_at=recently(),
        )
        row = self.in_use(tenant)["hr.biometric"]
        self.assertEqual(row["message"], "1 attendance machine sent punches in the last 14 days")
        AttendanceDevice.objects.filter(pk=device.pk).update(status=AttendanceDevice.Status.DISABLED)
        self.assertNotIn("hr.biometric", self.in_use(tenant))

    def test_tax(self):
        from apps.billing.models import Invoice

        tenant = make_shop("u-tax", BASIC - {"settings.tax"})
        Invoice.objects.create(
            tenant=tenant, number="B-0", status=Invoice.Status.CLOSED,
            closed_at=recently(), tax_amount=Decimal("0"),
        )
        self.assertNotIn("settings.tax", self.in_use(tenant))
        Invoice.objects.create(
            tenant=tenant, number="B-1", status=Invoice.Status.CLOSED,
            closed_at=recently(), tax_amount=Decimal("5.00"),
        )
        row = self.in_use(tenant)["settings.tax"]
        self.assertEqual(row["message"], "1 bill with GST in the last 14 days")
        self.assertTrue(row["on_after_move"])

    def test_day_close_kds_reservations_branches(self):
        from apps.cashdesk.services import open_session
        from apps.tables.models import Reservation

        tenant = make_shop("u-misc", BASIC | {"tables.floor"})
        branch = Branch.objects.get(tenant=tenant, is_default=True)
        owner = User.objects.get(tenant=tenant, role=User.Role.OWNER)
        open_session(tenant=tenant, branch=branch, user=owner, opening_float=Decimal("100"))
        User.objects.create_user(
            tenant=tenant, login_name="kit", password="pass12345", role=User.Role.KITCHEN
        )
        Reservation.objects.create(
            tenant=tenant, guest_name="Anu", starts_at=timezone.now() + timedelta(days=1)
        )
        Branch.objects.create(tenant=tenant, code="second", name="Second")
        rows = self.in_use(tenant)
        self.assertEqual(rows["billing.day_close"]["message"], "1 till session in the last 14 days")
        self.assertEqual(rows["orders.kds"]["message"], "1 kitchen login")
        self.assertEqual(rows["tables.reservations"]["message"], "1 upcoming reservation")
        self.assertEqual(rows["tenant.branches"]["message"], "2 active branches")

    def test_checks_are_tenant_scoped(self):
        from apps.printjobs.models import PrintAgent

        busy = make_shop("u-busy", RESTAURANT)
        PrintAgent.objects.create(tenant=busy, agent_id="c1", last_seen=recently())
        quiet = make_shop("u-quiet2", BASIC)
        self.assertEqual(self.in_use(quiet), {})


class ReportCommandTests(TestCase):
    def setUp(self):
        ensure_platform_tenant()
        self.a = make_shop("c-a", BASIC | {"tables.floor"})
        self.b = make_shop("c-b", COUNTER)

    def test_text_output_is_plain_labels(self):
        out = report()
        self.assertIn("c-a  |  c-a cafe", out)
        self.assertIn("Proposed        Restaurant (11 of 23)", out)
        self.assertIn("Gains           Kitchen screen, Printers, Day close", out)
        self.assertIn("Recommended     keep as is (Counter shop)", out)
        self.assertIn("SUMMARY  2 shops", out)
        self.assertIn("python manage.py modules_apply_presets --set c-a=restaurant", out)
        self.assertNotIn("platform", out)

    def test_shop_flag(self):
        out = report("--shop", "c-b")
        self.assertIn("c-b  |", out)
        self.assertNotIn("c-a  |", out)
        self.assertIn("Nothing to apply", out)
        with self.assertRaisesMessage(CommandError, "Shop 'nope' not found"):
            report("--shop", "nope")
        with self.assertRaisesMessage(CommandError, "not a shop"):
            report("--shop", "platform")

    def test_json_shape(self):
        data = json.loads(report("--json"))
        self.assertEqual(set(data), {"generated_at", "window_days", "shops", "summary"})
        self.assertEqual(data["window_days"], 14)
        row = {r["slug"]: r for r in data["shops"]}["c-a"]
        for key in (
            "slug", "name", "status", "status_label", "plan", "notes", "last_bill_at",
            "days_since_last_bill", "current", "current_labels", "current_count", "total",
            "current_label", "core_off", "describe", "proposed", "proposed_label", "keep",
            "gains", "gains_labels", "also_fits", "closest", "flags", "in_use_off",
            "set_arg", "recommended",
        ):
            self.assertIn(key, row)
        self.assertEqual(row["status"], "trial")
        self.assertEqual(row["set_arg"], "c-a=restaurant")
        self.assertEqual(
            set(data["summary"]),
            {"shops", "keep", "move", "with_flags", "with_in_use_off", "set_args", "apply_command"},
        )

    def test_report_makes_no_writes(self):
        before = {t.slug: list_tenant_feature_keys(t) for t in (self.a, self.b)}
        audit = AuditLog.objects.count()
        rows = PlanFeature.objects.count()
        with CaptureQueriesContext(connection) as ctx:
            report()
            report("--json")
        writes = [
            q["sql"]
            for q in ctx.captured_queries
            if q["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
        ]
        self.assertEqual(writes, [])
        self.assertTrue(any("SET TRANSACTION READ ONLY" in q["sql"] for q in ctx.captured_queries))
        self.assertEqual(AuditLog.objects.count(), audit)
        self.assertEqual(PlanFeature.objects.count(), rows)
        for t in (self.a, self.b):
            t.refresh_from_db()
            self.assertEqual(list_tenant_feature_keys(t), before[t.slug])
        # The read-only transaction is rolled back: writing still works afterwards.
        set_tenant_features(self.b, RESTAURANT)

    def test_database_refuses_a_write_during_the_report(self):
        from unittest import mock

        def sneaky_write(slug=None):
            Tenant.objects.filter(pk=self.a.pk).update(name="changed")
            return {}

        with mock.patch(
            "apps.core.management.commands.modules_preset_report.build_report", sneaky_write
        ):
            with self.assertRaisesMessage(Exception, "read-only transaction"):
                report()
        self.a.refresh_from_db()
        self.assertEqual(self.a.name, "c-a cafe")


# --- apply ------------------------------------------------------------------------------


class ApplyCommandTests(TestCase):
    def setUp(self):
        ensure_platform_tenant()
        self.shop = make_shop("a-shop", BASIC | {"tables.floor"})
        self.other = make_shop("a-other", BASIC | {"tables.floor"})

    def keys(self, tenant) -> set[str]:
        tenant.refresh_from_db()
        return set(list_tenant_feature_keys(tenant))

    def audits(self):
        return AuditLog.objects.filter(action="plan.modules.update")

    def test_dry_run_is_default_and_writes_nothing(self):
        out = apply("--set", "a-shop=restaurant")
        self.assertIn("Before   Basic + 1 extra (8 of 23)", out)
        self.assertIn("After    Restaurant (11 of 23)", out)
        self.assertIn("Turns on Kitchen screen, Printers, Day close", out)
        self.assertIn("Dry run: nothing saved. 1 of 1 shop would change.", out)
        self.assertEqual(self.keys(self.shop), BASIC | {"tables.floor"})
        self.assertFalse(self.audits().exists())
        out = apply("--set", "a-shop=restaurant", "--dry-run")
        self.assertIn("Dry run", out)
        self.assertFalse(self.audits().exists())

    def test_yes_writes_with_audit_and_leaves_other_shops(self):
        other_before = self.keys(self.other)
        out = apply("--set", "a-shop=restaurant", "--yes")
        self.assertIn("Saved: 1 shop changed", out)
        self.assertEqual(self.keys(self.shop), RESTAURANT)
        row = self.audits().get()
        self.assertEqual(row.tenant_id, self.shop.id)
        self.assertIsNone(row.actor_id)
        self.assertEqual(row.payload["reason"], "modules_apply_presets")
        self.assertEqual(set(row.payload["before"]), BASIC | {"tables.floor"})
        self.assertEqual(set(row.payload["after"]), RESTAURANT)
        self.assertEqual(row.payload["preset"], "restaurant")
        self.assertEqual(self.keys(self.other), other_before)
        # Running it again changes nothing and writes no second row.
        out = apply("--set", "a-shop=restaurant", "--yes")
        self.assertIn("No change", out)
        self.assertEqual(self.audits().count(), 1)

    def test_add_and_remove(self):
        apply(
            "--set", "a-shop=restaurant",
            "--add", "a-shop=inventory.waste",  # parent Stock comes with it
            "--remove", "a-shop=orders.kds",
            "--yes",
        )
        self.assertEqual(
            self.keys(self.shop),
            (RESTAURANT - {"orders.kds"}) | {"inventory.stock", "inventory.waste"},
        )
        # --add alone works on top of the current set.
        apply("--add", "a-other=staff.shifts", "--yes")
        self.assertEqual(self.keys(self.other), BASIC | {"tables.floor", "staff.shifts"})

    def test_blockers_refuse_and_nothing_changes(self):
        from apps.orders.models import Order
        from apps.tables.services import create_table

        set_tenant_features(self.shop, RESTAURANT)
        table = create_table(tenant=self.shop, code="T1", name="T1")
        Order.objects.create(tenant=self.shop, number="O-1", table=table, status=Order.Status.OPEN)
        for extra in ([], ["--yes"]):
            with self.assertRaisesMessage(CommandError, "nothing was changed"):
                apply("--set", "a-shop=counter", "--set", "a-other=restaurant", *extra)
        self.assertEqual(self.keys(self.shop), RESTAURANT)
        # The other named shop is not saved either (all or nothing).
        self.assertEqual(self.keys(self.other), BASIC | {"tables.floor"})
        self.assertFalse(self.audits().exists())
        out = io.StringIO()
        with self.assertRaises(CommandError):
            call_command("modules_apply_presets", "--set", "a-shop=counter", stdout=out)
        self.assertIn("Close 1 open table ticket first.", out.getvalue())

    def test_core_off_needs_confirm(self):
        with self.assertRaisesMessage(CommandError, "nothing was changed"):
            apply("--remove", "a-shop=core.staff", "--yes")
        self.assertIn("core.staff", self.keys(self.shop))
        out = apply("--remove", "a-shop=core.staff", "--confirm-core-off", "--yes")
        self.assertIn("CORE OFF Staff", out)
        self.assertNotIn("core.staff", self.keys(self.shop))
        self.assertEqual(self.audits().count(), 1)

    def test_unknown_inputs_refused(self):
        cases = [
            (["--set", "nope=restaurant"], "Shop not found: nope"),
            (["--set", "a-shop=giant"], "Unknown preset 'giant'"),
            (["--set", "a-shop=custom"], "Unknown preset 'custom'"),
            (["--add", "a-shop=tables.bogus"], "Unknown switch 'tables.bogus'"),
            (["--remove", "a-shop=nope"], "Unknown switch 'nope'"),
            (["--set", "platform=basic"], "Not a shop: platform"),
            (["--set", "a-shop"], "--set expects <shop>=<value>"),
            (["--set", "a-shop=basic", "--set", "a-shop=counter"], "Two different presets"),
            (["--add", "a-shop=staff.shifts", "--remove", "a-shop=staff.shifts"], "both --add and --remove"),
            ([], "Name at least one shop"),
            (["--set", "a-shop=basic", "--yes", "--dry-run"], "Pick one"),
        ]
        for args, message in cases:
            with self.assertRaisesMessage(CommandError, message):
                apply(*args)
        self.assertEqual(self.keys(self.shop), BASIC | {"tables.floor"})
        self.assertFalse(self.audits().exists())

    def test_old_preset_alias_accepted(self):
        apply("--set", "a-shop=small", "--yes")
        self.assertEqual(self.keys(self.shop), RESTAURANT)
