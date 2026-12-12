"""Module switches redesign, slice 1 (plan-modules.md, 2026-10-29): catalog, cascade,
presets, describe, preview, stop-first checks, PATCH rules + audit, migration part 1,
has_feature cache."""
from __future__ import annotations

import importlib
from datetime import timedelta
from decimal import Decimal

from django.apps import apps as django_apps
from django.contrib.admin.sites import site as admin_site
from django.test import RequestFactory, TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.core.models import Branch, Plan, PlanFeature, Tenant, User
from apps.core.plan_modules import (
    ALL_MODULE_KEYS,
    CORE_KEYS,
    MODULE_BY_KEY,
    PRESETS,
    apply_toggle,
    catalog_payload,
    describe_preset,
    diff_features,
    features_for_preset,
    normalize_preset,
    resolve_features,
)
from apps.core.services import (
    ensure_platform_tenant,
    list_tenant_feature_keys,
    provision_trial_tenant,
    set_tenant_features,
)

EVERYTHING = set(PRESETS["everything"])


def make_shop(slug: str, preset: str = "everything", seed_demo: bool = False) -> Tenant:
    return provision_trial_tenant(
        slug=slug,
        name=f"{slug} cafe",
        owner_email=f"owner@{slug}.test",
        password="pass12345",
        preset=preset,
        seed_demo=seed_demo,
    )


class CatalogTests(TestCase):
    def test_twenty_three_switches_in_five_areas(self):
        self.assertEqual(len(ALL_MODULE_KEYS), 23)
        self.assertEqual(
            {m.area for m in MODULE_BY_KEY.values()},
            {"core", "restaurant", "stock", "team", "business"},
        )
        self.assertEqual(
            CORE_KEYS,
            {
                "catalog.menu",
                "billing.pos",
                "billing.bills",
                "reports.sales",
                "core.staff",
                "settings.shop_profile",
                "settings.tax",
            },
        )
        self.assertEqual(
            set(MODULE_BY_KEY["inventory.transfers"].depends_on),
            {"inventory.stock", "tenant.branches"},
        )

    def test_catalog_payload_fields(self):
        rows = {r["key"]: r for r in catalog_payload()}
        self.assertEqual(
            set(rows["tables.floor"]),
            {"key", "label", "area", "core", "depends_on", "affects", "note"},
        )
        self.assertEqual(rows["tables.floor"]["label"], "Tables")
        self.assertEqual(rows["tables.floor"]["depends_on"], ["billing.pos"])
        self.assertIn("Admin › Tables", rows["tables.floor"]["affects"])
        self.assertEqual(rows["hardware.print"]["note"], "Bills still print from the browser.")
        self.assertEqual(rows["tables.floor"]["note"], "")
        self.assertTrue(all(r["affects"] for r in rows.values()))


class CascadeTests(TestCase):
    def test_menu_off_takes_everything_that_sells(self):
        after = apply_toggle(EVERYTHING, "catalog.menu", False)
        self.assertEqual(
            EVERYTHING - after,
            {
                "catalog.menu",
                "billing.pos",
                "billing.bills",
                "reports.sales",
                "tables.floor",
                "tables.reservations",
                "orders.kds",
                "hardware.print",
                "billing.day_close",
                "inventory.stock",
                "inventory.purchasing",
                "inventory.waste",
                "inventory.transfers",
                "inventory.production",
                "expenses.book",
            },
        )

    def test_transfers_on_pulls_stock_branches_menu(self):
        self.assertEqual(
            apply_toggle(set(), "inventory.transfers", True),
            {"inventory.transfers", "inventory.stock", "tenant.branches", "catalog.menu"},
        )
        self.assertEqual(
            resolve_features(["inventory.transfers"]),
            {"inventory.transfers", "inventory.stock", "tenant.branches", "catalog.menu"},
        )

    def test_branches_off_drops_transfers_only(self):
        after = apply_toggle(EVERYTHING, "tenant.branches", False)
        self.assertEqual(EVERYTHING - after, {"tenant.branches", "inventory.transfers"})
        # Orphan drop: either parent missing drops it (resolve_features puts parents back in
        # first unless asked not to).
        self.assertNotIn(
            "inventory.transfers",
            resolve_features(EVERYTHING - {"tenant.branches"}, ensure_parents=False),
        )
        self.assertIn("tenant.branches", resolve_features(EVERYTHING - {"tenant.branches"}))

    def test_staff_off_takes_shifts_and_attendance(self):
        after = apply_toggle(EVERYTHING, "core.staff", False)
        self.assertEqual(EVERYTHING - after, {"core.staff", "staff.shifts", "hr.biometric", "hr.payroll"})

    def test_diff_features(self):
        diff = diff_features(PRESETS["restaurant"], PRESETS["counter"])
        self.assertEqual(diff["turn_on"], ["staff.shifts", "reports.audit"])
        self.assertEqual(diff["turn_off"], ["tables.floor", "orders.kds"])
        self.assertEqual(diff["core_off"], [])
        diff = diff_features(PRESETS["basic"], {"core.staff"})
        self.assertEqual(
            diff["core_off"],
            [
                "catalog.menu",
                "billing.pos",
                "billing.bills",
                "reports.sales",
                "settings.shop_profile",
                "settings.tax",
            ],
        )


class PresetTests(TestCase):
    def test_preset_contents(self):
        self.assertEqual(PRESETS["basic"], CORE_KEYS)
        self.assertEqual(
            PRESETS["counter"] - CORE_KEYS,
            {"hardware.print", "billing.day_close", "staff.shifts", "reports.audit"},
        )
        self.assertEqual(
            PRESETS["restaurant"] - CORE_KEYS,
            {"tables.floor", "orders.kds", "hardware.print", "billing.day_close"},
        )
        self.assertEqual(PRESETS["everything"], frozenset(ALL_MODULE_KEYS))
        for keys in PRESETS.values():
            self.assertEqual(resolve_features(keys), set(keys))  # every preset is closed

    def test_aliases(self):
        self.assertEqual(normalize_preset("small"), "restaurant")
        self.assertEqual(normalize_preset(" BIG "), "everything")
        self.assertEqual(normalize_preset("custom"), "custom")
        self.assertEqual(features_for_preset("small"), set(PRESETS["restaurant"]))
        with self.assertRaises(ValueError):
            normalize_preset("medium")

    def test_describe_exact(self):
        for code, label in (
            ("basic", "Basic"),
            ("counter", "Counter shop"),
            ("restaurant", "Restaurant"),
            ("everything", "Everything"),
        ):
            self.assertEqual(
                describe_preset(PRESETS[code]),
                {"preset": code, "base": code, "extras": [], "missing": [], "label": label},
            )

    def test_describe_base_plus_extras(self):
        self.assertEqual(
            describe_preset(PRESETS["restaurant"] | {"staff.shifts"}),
            {
                "preset": "custom",
                "base": "restaurant",
                "extras": ["staff.shifts"],
                "missing": [],
                "label": "Restaurant + 1 extra",
            },
        )
        two = describe_preset(
            PRESETS["restaurant"] | {"tables.reservations", "inventory.stock"}
        )
        self.assertEqual(two["base"], "restaurant")
        self.assertEqual(two["extras"], ["tables.reservations", "inventory.stock"])
        self.assertEqual(two["label"], "Restaurant + 2 extras")
        self.assertEqual(describe_preset(CORE_KEYS | {"tenant.branches"})["label"], "Basic + 1 extra")

    def test_describe_tie_goes_to_restaurant(self):
        # Counter and Restaurant are both 11 switches; a set holding both → Restaurant.
        both = describe_preset(PRESETS["counter"] | PRESETS["restaurant"])
        self.assertEqual(both["base"], "restaurant")
        self.assertEqual(both["extras"], ["staff.shifts", "reports.audit"])
        self.assertEqual(both["label"], "Restaurant + 2 extras")

    def test_describe_everything_except(self):
        one = describe_preset(EVERYTHING - {"hr.biometric"})
        self.assertEqual(
            one,
            {
                "preset": "custom",
                "base": "everything",
                "extras": [],
                "missing": ["hr.biometric"],
                "label": "Everything except Attendance machine",
            },
        )
        two = describe_preset(EVERYTHING - {"hr.biometric", "settings.tax"})
        self.assertEqual(two["missing"], ["settings.tax", "hr.biometric"])
        self.assertEqual(two["label"], "Everything except Tax (GST) and Attendance machine")
        # Three off is no longer "except": nearest preset + extras.
        three = describe_preset(EVERYTHING - {"hr.biometric", "inventory.waste", "reports.audit"})
        self.assertEqual(three["base"], "restaurant")
        self.assertTrue(three["label"].startswith("Restaurant + "))

    def test_describe_custom_when_core_off(self):
        self.assertEqual(
            describe_preset(EVERYTHING - {"core.staff", "staff.shifts", "hr.biometric"}),
            {"preset": "custom", "base": None, "extras": [], "missing": [], "label": "Custom"},
        )
        self.assertEqual(describe_preset(set())["label"], "Custom")


class FeatureCacheTests(TestCase):
    def test_request_tenant_loads_once_and_follows_set_tenant_features(self):
        tenant = make_shop("cache1", preset="restaurant")
        tenant = Tenant.objects.get(pk=tenant.pk).enable_feature_cache()
        with self.assertNumQueries(1):
            self.assertTrue(tenant.has_feature("orders.kds"))
            self.assertTrue(tenant.has_feature("tables.floor"))
            self.assertFalse(tenant.has_feature("inventory.stock"))
        # Same instance, same request: a save through the service is seen at once.
        set_tenant_features(tenant, set(PRESETS["restaurant"]) - {"orders.kds"})
        self.assertFalse(tenant.has_feature("orders.kds"))

    def test_refresh_from_db_drops_cache(self):
        tenant = make_shop("cache2", preset="restaurant").enable_feature_cache()
        self.assertTrue(tenant.has_feature("orders.kds"))
        PlanFeature.objects.filter(plan=tenant.plan, feature_key="orders.kds").update(
            enabled=False
        )
        self.assertTrue(tenant.has_feature("orders.kds"))  # cached for this instance
        tenant.refresh_from_db()
        self.assertFalse(tenant.has_feature("orders.kds"))

    def test_without_cache_a_direct_row_change_is_seen(self):
        """Services, tasks and tests that hold a tenant across changes read fresh."""
        tenant = make_shop("cache5", preset="restaurant")
        self.assertTrue(tenant.has_feature("orders.kds"))
        PlanFeature.objects.filter(plan=tenant.plan, feature_key="orders.kds").update(
            enabled=False
        )
        self.assertFalse(tenant.has_feature("orders.kds"))

    def test_plan_change_reloads(self):
        tenant = make_shop("cache3", preset="restaurant").enable_feature_cache()
        self.assertTrue(tenant.has_feature("orders.kds"))
        other = make_shop("cache4", preset="basic")
        tenant.plan = other.plan
        self.assertFalse(tenant.has_feature("orders.kds"))

    def test_middleware_turns_the_cache_on(self):
        from apps.core.middleware import TenantMiddleware

        make_shop("cache6", preset="basic")
        request = RequestFactory().get("/api/v1/tenant/me/", HTTP_X_TENANT_SLUG="cache6")
        TenantMiddleware(lambda r: None).process_request(request)
        self.assertEqual(request.tenant.slug, "cache6")
        with self.assertNumQueries(1):
            self.assertTrue(request.tenant.has_feature("catalog.menu"))
            self.assertFalse(request.tenant.has_feature("orders.kds"))

    def test_no_plan_has_nothing(self):
        tenant = Tenant.objects.create(slug="noplan", name="No plan")
        self.assertFalse(tenant.has_feature("billing.pos"))


class OpsBase(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.platform = ensure_platform_tenant()
        self.ops = User.objects.create_superuser(
            email="ops@meelmate.in",
            password="ops-pass-12345",
            tenant=self.platform,
            login_name="opsuser",
        )
        self.auth = {"HTTP_AUTHORIZATION": f"Token {Token.objects.create(user=self.ops).key}"}

    def preview(self, tenant, body):
        return self.client.post(
            f"/api/v1/ops/tenants/{tenant.id}/features/preview/", body, format="json", **self.auth
        )

    def patch(self, tenant, body):
        return self.client.patch(
            f"/api/v1/ops/tenants/{tenant.id}/features/", body, format="json", **self.auth
        )

    def open_table_order(self, tenant, code="T1"):
        from apps.orders.models import Order
        from apps.tables.services import create_table

        table = create_table(tenant=tenant, code=code, name=code, capacity=2, sort_order=0)
        return Order.objects.create(
            tenant=tenant, number=f"ORD-{code}", table=table, status=Order.Status.OPEN
        )


class OpsModulesEndpointTests(OpsBase):
    def test_ops_modules_payload(self):
        res = self.client.get("/api/v1/ops/modules/", **self.auth)
        self.assertEqual(res.status_code, 200)
        data = res.data["data"]
        self.assertEqual(len(data["catalog"]), 23)
        self.assertEqual([a["key"] for a in data["areas"]], ["core", "restaurant", "stock", "team", "business"])
        self.assertEqual(data["areas"][0]["label"], "Core: basic shop")
        self.assertEqual(set(data["presets"]), {"basic", "counter", "restaurant", "everything"})
        self.assertEqual(data["preset_labels"]["counter"], "Counter shop")
        self.assertEqual(data["default_preset"], "basic")
        self.assertEqual(data["default_trial_days"], 14)

    def test_create_shop_defaults_to_basic(self):
        res = self.client.post(
            "/api/v1/ops/tenants/",
            {"name": "Plain Cafe", "slug": "plaincafe", "owner_username": "owner"},
            format="json",
            **self.auth,
        )
        self.assertEqual(res.status_code, 201)
        tenant = res.data["data"]["tenant"]
        self.assertEqual(set(tenant["features"]), set(PRESETS["basic"]))
        self.assertEqual(tenant["preset"], "basic")
        self.assertEqual(tenant["describe"]["label"], "Basic")

    def test_get_features_has_describe(self):
        tenant = make_shop("descshop", preset="restaurant")
        set_tenant_features(tenant, set(PRESETS["restaurant"]) | {"staff.shifts"})
        res = self.client.get(f"/api/v1/ops/tenants/{tenant.id}/features/", **self.auth)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"]["describe"]["label"], "Restaurant + 1 extra")
        self.assertEqual(res.data["data"]["preset"], "custom")

    def test_shop_facing_payloads_expose_new_keys(self):
        tenant = make_shop("newkeys", preset="basic")
        owner = User.objects.get(tenant=tenant, role=User.Role.OWNER)
        token = Token.objects.create(user=owner).key
        headers = {"HTTP_X_TENANT_SLUG": "newkeys", "HTTP_AUTHORIZATION": f"Token {token}"}
        me = self.client.get("/api/v1/tenant/me/", **headers)
        auth_me = self.client.get("/api/v1/auth/me/", **headers)
        public = APIClient().get("/api/v1/public/shops/newkeys/")
        for res in (me, auth_me, public):
            self.assertEqual(res.status_code, 200)
            self.assertEqual(set(res.data["data"]["features"]), set(PRESETS["basic"]))

    def test_stray_keys_are_not_exposed(self):
        tenant = make_shop("strays", preset="basic")
        PlanFeature.objects.create(plan=tenant.plan, feature_key="sync.offline", enabled=True)
        public = APIClient().get("/api/v1/public/shops/strays/")
        self.assertNotIn("sync.offline", public.data["data"]["features"])

    def test_plan_feature_admin_is_read_only(self):
        request = RequestFactory().get("/admin/")
        request.user = self.ops
        model_admin = admin_site._registry[PlanFeature]
        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_change_permission(request))
        self.assertFalse(model_admin.has_delete_permission(request))


class PreviewTests(OpsBase):
    def test_preview_payload_shape_and_nothing_saved(self):
        tenant = make_shop("prevshop", preset="everything", seed_demo=True)
        before = list_tenant_feature_keys(tenant)
        res = self.preview(tenant, {"enabled": {"catalog.menu": False}})
        self.assertEqual(res.status_code, 200)
        data = res.data["data"]
        self.assertEqual(
            set(data),
            {
                "before", "after", "turn_on", "turn_off", "core_off", "describe",
                "screens_off", "screens_on", "blockers", "notes", "counts", "can_save",
                "needs_core_confirm",
            },
        )
        self.assertEqual(data["turn_on"], [])
        self.assertEqual(data["turn_off"][0], "catalog.menu")
        self.assertIn("inventory.transfers", data["turn_off"])
        self.assertEqual(
            data["core_off"], ["catalog.menu", "billing.pos", "billing.bills", "reports.sales"]
        )
        self.assertEqual(data["describe"]["label"], "Custom")
        self.assertEqual(data["screens_off"][0]["label"], "Menu")
        self.assertIn("POS menu grid", data["screens_off"][0]["affects"])
        self.assertEqual(data["blockers"], [])
        self.assertIn(
            {"key": "hardware.print", "message": "Bills still print from the browser."},
            data["notes"],
        )
        counts = {(c["key"], c["label"]): c["count"] for c in data["counts"]}
        from apps.catalog.models import MenuItem

        self.assertEqual(
            counts[("catalog.menu", "menu items")],
            MenuItem.objects.for_tenant(tenant).filter(is_active=True).count(),
        )
        self.assertGreater(counts[("tables.floor", "tables")], 0)
        self.assertTrue(data["can_save"])
        self.assertTrue(data["needs_core_confirm"])
        self.assertEqual(list_tenant_feature_keys(tenant), before)  # nothing saved

    def test_preview_turn_on_stock_note_and_screens_on(self):
        tenant = make_shop("stockon", preset="restaurant")
        data = self.preview(tenant, {"enabled": {"inventory.waste": True}}).data["data"]
        self.assertEqual(data["turn_on"], ["inventory.stock", "inventory.waste"])
        self.assertEqual([s["key"] for s in data["screens_on"]], data["turn_on"])
        self.assertIn(
            {
                "key": "inventory.stock",
                "message": "Count stock first: levels were not updated while Stock was off.",
            },
            data["notes"],
        )
        self.assertFalse(data["needs_core_confirm"])
        self.assertEqual(data["describe"]["label"], "Restaurant + 2 extras")

    def test_kot_note_only_while_printers_stays_on(self):
        kot = {"key": "orders.kds", "message": "KOT still prints if Printers is on."}
        tenant = make_shop("kotnote", preset="everything")
        kds_only = self.preview(tenant, {"enabled": {"orders.kds": False}}).data["data"]
        self.assertIn(kot, kds_only["notes"])
        both = self.preview(
            tenant, {"enabled": {"orders.kds": False, "hardware.print": False}}
        ).data["data"]
        self.assertNotIn(kot, both["notes"])
        self.assertIn(
            {"key": "hardware.print", "message": "Bills still print from the browser."},
            both["notes"],
        )

    def test_counts_say_one_or_many(self):
        from apps.inventory.models import Supplier

        tenant = make_shop("onecount", preset="everything")
        Supplier.objects.create(tenant=tenant, name="Only supplier", code="S1")
        data = self.preview(tenant, {"enabled": {"inventory.purchasing": False}}).data["data"]
        self.assertIn(
            {"key": "inventory.purchasing", "label": "supplier", "count": 1}, data["counts"]
        )
        Supplier.objects.create(tenant=tenant, name="Second supplier", code="S2")
        data = self.preview(tenant, {"enabled": {"inventory.purchasing": False}}).data["data"]
        self.assertIn(
            {"key": "inventory.purchasing", "label": "suppliers", "count": 2}, data["counts"]
        )

    def test_preview_validation_and_access(self):
        tenant = make_shop("prevval", preset="basic")
        self.assertEqual(self.preview(tenant, {}).status_code, 400)
        self.assertEqual(self.preview(tenant, {"features": ["nope.key"]}).status_code, 400)
        owner = User.objects.get(tenant=tenant, role=User.Role.OWNER)
        res = APIClient().post(
            f"/api/v1/ops/tenants/{tenant.id}/features/preview/",
            {"preset": "everything"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=owner).key}",
        )
        self.assertEqual(res.status_code, 403)  # shop owner is not ops
        platform = self.preview(self.platform, {"preset": "basic"})
        self.assertEqual(platform.status_code, 400)


class BlockerTests(OpsBase):
    def codes(self, tenant, body):
        res = self.preview(tenant, body)
        self.assertEqual(res.status_code, 200)
        return {b["code"]: b for b in res.data["data"]["blockers"]}, res.data["data"]

    def test_open_table_ticket_blocks_tables_off(self):
        tenant = make_shop("blk-tables", preset="restaurant")
        self.open_table_order(tenant)
        blockers, data = self.codes(tenant, {"enabled": {"tables.floor": False}})
        self.assertEqual(
            blockers["open_table_tickets"],
            {
                "key": "tables.floor",
                "code": "open_table_tickets",
                "message": "Close 1 open table ticket first.",
                "count": 1,
            },
        )
        self.assertFalse(data["can_save"])
        # Cascade counts: POS off takes Tables with it, so the same blocker applies.
        blockers, _ = self.codes(
            tenant, {"enabled": {"billing.pos": False}, "confirm_core_off": True}
        )
        self.assertIn("open_table_tickets", blockers)

    def test_open_till_blocks_day_close_off(self):
        from apps.cashdesk.services import open_session

        tenant = make_shop("blk-till", preset="restaurant")
        branch = Branch.objects.get(tenant=tenant, is_default=True)
        owner = User.objects.get(tenant=tenant, role=User.Role.OWNER)
        open_session(tenant=tenant, branch=branch, user=owner, opening_float=Decimal("500"))
        blockers, _ = self.codes(tenant, {"enabled": {"billing.day_close": False}})
        self.assertEqual(blockers["till_open"]["message"], "Close today's till first.")

    def test_two_branches_block_branches_off(self):
        tenant = make_shop("blk-branch", preset="everything")
        Branch.objects.create(tenant=tenant, code="second", name="Second")
        blockers, data = self.codes(tenant, {"enabled": {"tenant.branches": False}})
        self.assertEqual(blockers["extra_branches"]["count"], 1)
        self.assertEqual(data["turn_off"], ["inventory.transfers", "tenant.branches"])
        # An inactive extra branch does not block.
        Branch.objects.filter(tenant=tenant, code="second").update(is_active=False)
        blockers, _ = self.codes(tenant, {"enabled": {"tenant.branches": False}})
        self.assertNotIn("extra_branches", blockers)

    def test_gstin_on_regular_blocks_tax_off(self):
        tenant = make_shop("blk-gst", preset="basic")
        Tenant.objects.filter(pk=tenant.pk).update(
            gstin="32ABCDE1234F1Z5", tax_regime=Tenant.TaxRegime.REGULAR
        )
        blockers, data = self.codes(tenant, {"enabled": {"settings.tax": False}})
        self.assertIn("gst_registered", blockers)
        self.assertIn(
            {"key": "settings.tax", "message": "New bills print as Bill of supply with no GST."},
            data["notes"],
        )
        Tenant.objects.filter(pk=tenant.pk).update(tax_regime=Tenant.TaxRegime.COMPOSITION)
        blockers, _ = self.codes(tenant, {"enabled": {"settings.tax": False}})
        self.assertNotIn("gst_registered", blockers)

    def test_branch_gstin_counts_too(self):
        tenant = make_shop("blk-brgst", preset="basic")
        Branch.objects.filter(tenant=tenant, is_default=True).update(gstin="32ABCDE1234F1Z5")
        blockers, _ = self.codes(tenant, {"enabled": {"settings.tax": False}})
        self.assertIn("gst_registered", blockers)

    def test_open_bills_block_tax_change_both_ways(self):
        from apps.billing.models import Invoice
        from apps.orders.models import Order

        tenant = make_shop("blk-bills", preset="basic")
        order = Order.objects.create(tenant=tenant, number="ORD-1", status=Order.Status.OPEN)
        blockers, _ = self.codes(tenant, {"enabled": {"settings.tax": False}})
        self.assertEqual(
            blockers["open_bills"]["message"],
            "Close or settle 1 open bill first, so no bill changes GST halfway.",
        )
        # An open order with its unpaid bill counts once.
        invoice = Invoice.objects.create(tenant=tenant, number="INV-1")
        order.invoice = invoice
        order.save(update_fields=["invoice"])
        blockers, _ = self.codes(tenant, {"enabled": {"settings.tax": False}})
        self.assertEqual(blockers["open_bills"]["count"], 1)
        # Turning Tax back on is blocked the same way.
        Order.objects.filter(pk=order.pk).update(status=Order.Status.BILLED)
        set_tenant_features(tenant, set(PRESETS["basic"]) - {"settings.tax"})
        blockers, _ = self.codes(tenant, {"enabled": {"settings.tax": True}})
        self.assertEqual(blockers["open_bills"]["count"], 1)  # the unpaid invoice
        Invoice.objects.filter(pk=invoice.pk).update(status=Invoice.Status.CLOSED)
        blockers, _ = self.codes(tenant, {"enabled": {"settings.tax": True}})
        self.assertEqual(blockers, {})

    def test_blockers_are_tenant_scoped(self):
        busy = make_shop("blk-busy", preset="restaurant")
        self.open_table_order(busy)
        Branch.objects.create(tenant=busy, code="second", name="Second")
        quiet = make_shop("blk-quiet", preset="everything")
        blockers, _ = self.codes(
            quiet, {"enabled": {"tables.floor": False, "tenant.branches": False}}
        )
        self.assertEqual(blockers, {})


class PatchTests(OpsBase):
    def test_409_when_blocked_and_nothing_changes(self):
        tenant = make_shop("p409", preset="restaurant")
        self.open_table_order(tenant)
        res = self.patch(tenant, {"enabled": {"tables.floor": False}})
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["error"]["code"], "module_blocked")
        self.assertEqual(
            res.data["error"]["details"]["blockers"][0]["code"], "open_table_tickets"
        )
        self.assertEqual(res.data["error"]["message"], "Close 1 open table ticket first.")
        self.assertIn("tables.floor", list_tenant_feature_keys(tenant))
        self.assertFalse(AuditLog.objects.filter(action="plan.modules.update").exists())

    def test_400_core_off_needs_confirm(self):
        tenant = make_shop("p400", preset="counter")
        res = self.patch(tenant, {"enabled": {"core.staff": False}})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["code"], "core_confirm_required")
        self.assertEqual(res.data["error"]["details"]["core_off"], ["core.staff"])
        self.assertIn("core.staff", list_tenant_feature_keys(tenant))

        ok = self.patch(tenant, {"enabled": {"core.staff": False}, "confirm_core_off": True})
        self.assertEqual(ok.status_code, 200)
        features = set(ok.data["data"]["features"])
        self.assertNotIn("core.staff", features)
        self.assertNotIn("staff.shifts", features)  # cascade
        self.assertEqual(ok.data["data"]["describe"]["label"], "Custom")
        self.assertEqual(ok.data["data"]["tenant"]["describe"]["label"], "Custom")

    def test_success_writes_audit_with_actor(self):
        tenant = make_shop("paudit", preset="basic")
        res = self.patch(tenant, {"preset": "restaurant"})
        self.assertEqual(res.status_code, 200)
        row = AuditLog.objects.get(tenant=tenant, action="plan.modules.update")
        self.assertEqual(row.actor_id, self.ops.id)
        self.assertEqual(row.object_id, str(tenant.id))
        self.assertEqual(set(row.payload["before"]), set(PRESETS["basic"]))
        self.assertEqual(set(row.payload["after"]), set(PRESETS["restaurant"]))
        self.assertEqual(
            row.payload["turn_on"],
            ["tables.floor", "orders.kds", "hardware.print", "billing.day_close"],
        )
        self.assertEqual(row.payload["turn_off"], [])
        self.assertEqual(row.payload["preset"], "restaurant")
        # Saving the same set again writes no second row.
        again = self.patch(tenant, {"features": sorted(PRESETS["restaurant"])})
        self.assertEqual(again.status_code, 200)
        self.assertEqual(
            AuditLog.objects.filter(tenant=tenant, action="plan.modules.update").count(), 1
        )

    def test_trial_days_change_is_audited_once(self):
        tenant = make_shop("ptrial", preset="basic")
        url = f"/api/v1/ops/tenants/{tenant.id}/"
        self.client.patch(url, {"trial_days": 30}, format="json", **self.auth)
        self.client.patch(url, {"trial_days": 30}, format="json", **self.auth)
        rows = AuditLog.objects.filter(tenant=tenant, action="tenant.trial.update")
        self.assertEqual(rows.count(), 1)
        self.assertEqual(rows.get().payload["trial_days"], 30)
        self.assertEqual(rows.get().actor_id, self.ops.id)


class MigrationPart1Tests(TestCase):
    migration = importlib.import_module("apps.core.migrations.0031_plan_modules_redesign_part1")

    @staticmethod
    def rows(plan) -> dict[str, bool]:
        return dict(PlanFeature.objects.filter(plan=plan).values_list("feature_key", "enabled"))

    def make_plan(self, code, on, off=()):
        plan = Plan.objects.create(code=code, name=code)
        for key in on:
            PlanFeature.objects.create(plan=plan, feature_key=key, enabled=True)
        for key in off:
            PlanFeature.objects.create(plan=plan, feature_key=key, enabled=False)
        return plan

    def test_new_keys_follow_old_screens(self):
        chain = self.make_plan(
            "old_chain", ["billing.pos", "inventory.stock", "tenant.branches", "settings.tax"]
        )
        stock_only = self.make_plan("old_stock", ["billing.pos", "inventory.stock"], ["tenant.branches"])
        cafe = self.make_plan("old_cafe", ["billing.pos", "tables.floor"], ["settings.tax"])
        Tenant.objects.create(slug="planless", name="Plan Less")
        self.migration.forwards(django_apps, None)
        self.migration.forwards(django_apps, None)  # idempotent

        for plan in (chain, stock_only, cafe):
            r = self.rows(plan)
            for key in ("catalog.menu", "core.staff", "reports.sales", "settings.tax"):
                self.assertTrue(r[key], (plan.code, key))
        self.assertTrue(self.rows(chain)["inventory.purchasing"])
        self.assertTrue(self.rows(chain)["inventory.waste"])
        self.assertTrue(self.rows(chain)["inventory.transfers"])
        self.assertTrue(self.rows(stock_only)["inventory.purchasing"])
        self.assertTrue(self.rows(stock_only)["inventory.waste"])
        self.assertFalse(self.rows(stock_only)["inventory.transfers"])
        for key in ("inventory.purchasing", "inventory.waste", "inventory.transfers"):
            self.assertFalse(self.rows(cafe)[key])
        # Old switches untouched.
        self.assertTrue(self.rows(cafe)["tables.floor"])

        tenant = Tenant.objects.get(slug="planless")
        self.assertEqual(tenant.plan.code, "shop_planless")
        on = {k for k, v in self.rows(tenant.plan).items() if v}
        self.assertEqual(on, set(self.migration.PLANLESS_ON))
        # The migration's frozen copy of the catalog (2026-10-29: 20 keys); switches added later
        # (expenses.book, hr.payroll, inventory.production) get no row and stay off.
        self.assertEqual(set(self.rows(tenant.plan)), set(self.migration.ALL_KEYS))
        self.assertEqual(
            set(ALL_MODULE_KEYS) - set(self.migration.ALL_KEYS),
            {"expenses.book", "hr.payroll", "inventory.production"},
        )
        self.assertEqual(resolve_features(on), on)  # a valid set
        # Holds both Counter and Restaurant (11 each): the tie goes to Counter.
        self.assertEqual(describe_preset(on)["label"], "Restaurant + 3 extras")

    def test_platform_tenant_left_alone_and_reverse(self):
        platform = ensure_platform_tenant()
        Tenant.objects.filter(pk=platform.pk).update(plan=None)
        plan = self.make_plan("old_rev", ["billing.pos"], ["settings.tax"])
        self.migration.forwards(django_apps, None)
        platform.refresh_from_db()
        self.assertIsNone(platform.plan_id)
        self.migration.backwards(django_apps, None)
        r = self.rows(plan)
        for key in self.migration.NEW_KEYS:
            self.assertNotIn(key, r)
        self.assertTrue(r["settings.tax"])  # tax stays on
        self.assertTrue(r["billing.pos"])
