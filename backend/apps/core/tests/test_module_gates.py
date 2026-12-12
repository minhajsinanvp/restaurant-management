"""Module switches, slice 3: the server refuses switched-off modules.

Contract: docs/v2/types/plan-modules.md § Server gating map, § What each switch covers.
"""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.billing.models import Invoice
from apps.billing.receipt import build_receipt
from apps.catalog.models import Category, MenuItem
from apps.catalog.services import create_menu_item
from apps.core.models import TaxProfile, Tenant, User
from apps.core.module_gates import OPEN_ROUTES, ROUTE_MODULES, SETTINGS_FIELD_MODULES
from apps.core.permissions import HasPlanFeature
from apps.core.plan_modules import (
    ALL_MODULE_KEYS,
    MODULE_BY_KEY,
    apply_toggle,
    features_for_preset,
)
from apps.core.services import (
    ensure_platform_tenant,
    provision_trial_tenant,
    set_tenant_features,
)
from apps.core.tests.test_tenant_isolation import api_endpoints
from apps.inventory.models import StockItem, Supplier
from apps.orders.models import Order
from apps.orders.quick_sale import kitchen_in_use
from apps.printjobs.models import PrintAgent, PrintJob
from apps.printjobs.services import (
    enqueue_drawer_kick,
    enqueue_z_report_if_enabled,
    update_branch_print_settings,
)
from apps.printjobs.tokens import ensure_print_agent_token
from apps.tables.models import Table
from apps.tables.services import create_table

D = Decimal
EVERYTHING = set(ALL_MODULE_KEYS)


def _off(key: str) -> set[str]:
    """Everything except ``key`` (and what needs it)."""
    return apply_toggle(EVERYTHING, key, False)


class _Shop:
    """One shop + owner; ``features(...)`` switches the plan; API helpers."""

    slug = "gates"
    preset = "everything"

    @classmethod
    def make(cls, slug: str, *, preset: str = "everything", seed_demo: bool = False) -> dict:
        tenant = provision_trial_tenant(
            slug=slug,
            name=f"{slug} cafe",
            owner_email=f"owner@{slug}.test",
            password="pass12345",
            preset=preset,
            seed_demo=seed_demo,
        )
        owner = User.objects.get(email=f"owner@{slug}.test")
        category = Category.objects.for_tenant(tenant).order_by("sort_order").first()
        if category is None:
            category = Category.objects.create(tenant=tenant, name="Tea", slug="tea")
        gst5 = TaxProfile.objects.for_tenant(tenant).get(code="gst_5")
        tea = create_menu_item(
            tenant=tenant, category=category, name="Gate Tea", base_price=D("100.00"),
            tax_profile=gst5,
        )
        return {"tenant": tenant, "owner": owner, "tea": tea}

    @classmethod
    def setUpTestData(cls):
        for key, value in cls.make(cls.slug, preset=cls.preset).items():
            setattr(cls, key, value)

    def setUp(self):
        self.tenant.refresh_from_db()

    def features(self, keys) -> None:
        set_tenant_features(self.tenant, set(keys))

    def api(self, user=None) -> APIClient:
        user = user or self.owner
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=user)[0].key}",
            HTTP_X_TENANT_SLUG=self.tenant.slug,
        )
        return client

    def call(self, method: str, path: str, body=None, *, user=None):
        client = self.api(user)
        fn = getattr(client, method.lower())
        if method.upper() in ("GET", "HEAD"):
            return fn(path)
        return fn(path, body if body is not None else {}, format="json")

    def assert_module_off(self, res, key: str):
        self.assertEqual(res.status_code, 403, res.content)
        err = res.data["error"]
        self.assertEqual(err["code"], "feature_disabled")
        self.assertEqual(err["details"], {"module": key})
        self.assertEqual(err["message"], f"{MODULE_BY_KEY[key].label} is turned off for this shop.")

    def sale(self, action="pay", method="cash", qty="1", expect=201):
        body = {
            "action": action,
            "lines": [{"menu_item_id": str(self.tea.id), "quantity": qty}],
        }
        if action == "pay":
            body["payment"] = {"method": method}
        res = self.call("POST", "/api/v1/orders/quick-sale/", body)
        self.assertEqual(res.status_code, expect, res.content)
        return res


# --- the map itself -------------------------------------------------------------------------


class GatingMapTests(TestCase):
    def test_every_api_route_is_classified_once(self):
        names = set()
        for name, path, cls, _methods in api_endpoints():
            names.add(name)
            gated, open_ = name in ROUTE_MODULES, name in OPEN_ROUTES
            self.assertTrue(
                gated or open_,
                f"{name} ({path}) is in neither ROUTE_MODULES nor OPEN_ROUTES "
                "(apps/core/module_gates.py)",
            )
            self.assertFalse(gated and open_, f"{name} is both gated and open")
            if gated:
                self.assertIn(HasPlanFeature, tuple(cls.permission_classes), name)
                spec = ROUTE_MODULES[name]
                own = cls.__dict__.get("required_feature")
                own = own.__func__ if isinstance(own, staticmethod) else own
                self.assertEqual(own, spec, name)
        # Every mapped name exists (install_module_gates also refuses unknown names).
        self.assertEqual(set(ROUTE_MODULES) - names, set())
        self.assertEqual(set(OPEN_ROUTES) - names, set())

    def test_keys_in_map_are_catalog_keys(self):
        def keys(spec):
            if isinstance(spec, str):
                return {spec}
            if isinstance(spec, tuple):
                return set(spec)
            if isinstance(spec, dict):
                out = set()
                for v in spec.values():
                    out |= keys(v) if v else set()
                return out
            return set()

        for name, spec in ROUTE_MODULES.items():
            self.assertLessEqual(keys(spec), set(ALL_MODULE_KEYS), name)
        self.assertLessEqual(set(SETTINGS_FIELD_MODULES.values()), set(ALL_MODULE_KEYS))


# --- one off / on test per module --------------------------------------------------------------

#: (module, method, path, body, statuses that mean "the gate let it through")
REPRESENTATIVE = [
    ("catalog.menu", "GET", "/api/v1/catalog/categories/", None, {200}),
    ("billing.pos", "GET", "/api/v1/orders/open/", None, {200}),
    ("billing.bills", "GET", "/api/v1/billing/invoices/", None, {200}),
    ("reports.sales", "GET", "/api/v1/reporting/staff/", None, {200}),
    ("core.staff", "POST", "/api/v1/staff/", {"username": "gnew", "password": "pass12345", "role": "cashier"}, {201}),
    ("settings.shop_profile", "PATCH", "/api/v1/tenant/settings/", {"bill_footer": "Thanks"}, {200}),
    ("settings.tax", "POST", "/api/v1/tax-profiles/", {"code": "gst_12x", "name": "GST 12", "rate_percent": "12.00"}, {201}),
    ("tables.floor", "GET", "/api/v1/tables/floor/", None, {200}),
    ("tables.reservations", "GET", "/api/v1/tables/reservations/", None, {200}),
    ("orders.kds", "GET", "/api/v1/orders/kds/", None, {200}),
    ("hardware.print", "GET", "/api/v1/print-jobs/agents/", None, {200}),
    ("billing.day_close", "GET", "/api/v1/cashdesk/sessions/current/", None, {200}),
    ("inventory.stock", "GET", "/api/v1/inventory/items/", None, {200}),
    ("inventory.purchasing", "GET", "/api/v1/inventory/suppliers/", None, {200}),
    ("inventory.waste", "GET", "/api/v1/inventory/waste/", None, {200}),
    ("inventory.transfers", "GET", "/api/v1/inventory/transfers/", None, {200}),
    ("staff.shifts", "GET", "/api/v1/shifts/me/", None, {200}),
    ("hr.biometric", "GET", "/api/v1/biometric/devices/", None, {200}),
    ("tenant.branches", "POST", "/api/v1/branches/", {"code": "second", "name": "Second"}, {201}),
    ("reports.audit", "GET", "/api/v1/audit/logs/", None, {200}),
    ("expenses.book", "GET", "/api/v1/expenses/settings/", None, {200}),
    ("hr.payroll", "GET", "/api/v1/payroll/staff/", None, {200}),
    ("inventory.production", "GET", "/api/v1/production/recipes/", None, {200}),
]


class ModuleOffOnTests(_Shop, TestCase):
    slug = "gateoffon"

    def test_every_module_has_a_representative(self):
        self.assertEqual({row[0] for row in REPRESENTATIVE}, set(ALL_MODULE_KEYS))

    def test_off_refuses_with_feature_disabled(self):
        for key, method, path, body, _ok in REPRESENTATIVE:
            with self.subTest(module=key):
                self.features(_off(key))
                self.assert_module_off(self.call(method, path, body), key)

    def test_on_lets_it_through(self):
        self.features(EVERYTHING)
        for key, method, path, body, ok in REPRESENTATIVE:
            with self.subTest(module=key):
                res = self.call(method, path, body)
                self.assertIn(res.status_code, ok, (key, res.content))

    def test_role_check_runs_before_the_module_gate(self):
        self.features(_off("tables.floor"))
        waiter = User.objects.create_user(
            tenant=self.tenant, login_name="gwait", password="pass12345", role=User.Role.WAITER
        )
        res = self.call("POST", "/api/v1/tables/", {"code": "T9"}, user=waiter)
        self.assertEqual(res.data["error"]["code"], "role_forbidden")

    def test_other_shop_token_still_tenant_mismatch(self):
        other = self.make("gateother")
        self.features(_off("tables.floor"))
        res = self.api(other["owner"]).get(
            "/api/v1/tables/floor/", HTTP_X_TENANT_SLUG=self.tenant.slug
        )
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.data["error"]["code"], "tenant_mismatch")


class SharedReadsTests(_Shop, TestCase):
    """Basic shop (and Basic minus Reports): what always-on / core screens read stays 200."""

    slug = "gateshared"

    def test_shared_reads_stay_open_on_a_basic_shop(self):
        self.features(features_for_preset("basic"))
        for path in (
            "/api/v1/tenant/me/",
            "/api/v1/auth/me/",
            "/api/v1/tenant/settings/",
            "/api/v1/print-jobs/settings/",
            "/api/v1/tax-profiles/",
            "/api/v1/branches/",
            "/api/v1/staff/",
            "/api/v1/onboarding/",
            "/api/v1/reporting/day/",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.call("GET", path).status_code, 200, path)

    def test_writes_of_shared_reads_follow_their_module(self):
        self.features(_off("settings.tax") & _off("tenant.branches") & _off("core.staff"))
        self.assertEqual(self.call("GET", "/api/v1/tax-profiles/").status_code, 200)
        self.assert_module_off(
            self.call("POST", "/api/v1/tax-profiles/", {"code": "x", "name": "x", "rate_percent": "1"}),
            "settings.tax",
        )
        branch_id = self.call("GET", "/api/v1/branches/").data["data"][0]["id"]
        self.assertEqual(self.call("GET", f"/api/v1/branches/{branch_id}/").status_code, 200)
        self.assert_module_off(
            self.call("PATCH", f"/api/v1/branches/{branch_id}/", {"name": "x"}), "tenant.branches"
        )
        self.assertEqual(self.call("GET", "/api/v1/staff/").status_code, 200)
        cashier = User.objects.create_user(
            tenant=self.tenant, login_name="gcash", password="pass12345", role=User.Role.CASHIER
        )
        self.assert_module_off(
            self.call("POST", f"/api/v1/staff/{cashier.id}/active/", {"is_active": False}),
            "core.staff",
        )

    def test_dashboard_window_of_day_report_stays_open_without_reports(self):
        self.features(_off("reports.sales"))
        today = self.call("GET", "/api/v1/reporting/day/")
        self.assertEqual(today.status_code, 200, today.content)
        to = today.data["data"]["date_to"]
        frm = (timezone.datetime.fromisoformat(to) - timedelta(days=6)).date().isoformat()
        week = self.call("GET", f"/api/v1/reporting/day/?from={frm}&to={to}")
        self.assertEqual(week.status_code, 200, week.content)
        # Anything beyond the dashboard is Reports.
        older = (timezone.datetime.fromisoformat(to) - timedelta(days=7)).date().isoformat()
        self.assert_module_off(
            self.call("GET", f"/api/v1/reporting/day/?from={older}&to={to}"), "reports.sales"
        )
        self.assert_module_off(
            self.call("GET", f"/api/v1/reporting/day/?date={frm}"), "reports.sales"
        )
        self.assert_module_off(
            self.call("GET", "/api/v1/reporting/day/?branch=main"), "reports.sales"
        )
        self.assert_module_off(self.call("GET", "/api/v1/reporting/staff/"), "reports.sales")
        # POS floor "my day" is POS billing, not Reports.
        self.assertEqual(self.call("GET", "/api/v1/reporting/staff/me/").status_code, 200)

    def test_dashboard_calls_with_the_admin_branch_header_on_a_one_branch_shop(self):
        """The admin client sends X-Branch-Id on every call; the dashboard's two day-report
        calls stay open with Reports and Branches off (the header is not a branch filter)."""
        self.features(_off("reports.sales") & _off("tenant.branches"))
        branch_id = self.call("GET", "/api/v1/branches/").data["data"][0]["id"]
        api = self.api()
        today = api.get("/api/v1/reporting/day/", HTTP_X_BRANCH_ID=branch_id)
        self.assertEqual(today.status_code, 200, today.content)
        self.assertEqual(today.data["data"]["branch_scope"], "all")
        to = today.data["data"]["date_to"]
        frm = (timezone.datetime.fromisoformat(to) - timedelta(days=6)).date().isoformat()
        week = api.get(f"/api/v1/reporting/day/?from={frm}&to={to}", HTTP_X_BRANCH_ID=branch_id)
        self.assertEqual(week.status_code, 200, week.content)
        # Recent bills is bill history: its own switch, and the dashboard tolerates a 403.
        self.assertEqual(
            api.get("/api/v1/billing/invoices/?status=closed", HTTP_X_BRANCH_ID=branch_id).status_code,
            200,
        )

    def test_item_profit_needs_reports_and_stock(self):
        self.features(_off("inventory.stock"))
        self.assert_module_off(
            self.call("GET", "/api/v1/reporting/item-profit/"), "inventory.stock"
        )
        self.features(EVERYTHING)
        self.assertEqual(self.call("GET", "/api/v1/reporting/item-profit/").status_code, 200)

    def test_attendance_report_open_with_shifts_or_attendance_machine(self):
        self.features(_off("staff.shifts"))  # attendance machine still on
        report = "/api/v1/shifts/report/?date=2026-10-01"
        self.assertEqual(self.call("GET", report).status_code, 200)
        # The list, my-days and requests serve Admin fixes and the staff app too (staff-shifts.md
        # § Staff app attendance); the POS clock in / out stays Shifts only.
        self.assertEqual(self.call("GET", "/api/v1/shifts/").status_code, 200)
        self.assertEqual(self.call("GET", "/api/v1/shifts/my-days/").status_code, 200)
        self.assertEqual(self.call("GET", "/api/v1/shifts/requests/").status_code, 200)
        self.assert_module_off(self.call("POST", "/api/v1/shifts/clock-in/"), "staff.shifts")
        self.assert_module_off(self.call("GET", "/api/v1/shifts/me/"), "staff.shifts")
        self.features(_off("staff.shifts") - {"hr.biometric"})
        self.assert_module_off(self.call("GET", report), "staff.shifts")
        self.assert_module_off(self.call("GET", "/api/v1/shifts/my-days/"), "staff.shifts")

    def test_print_agent_poll_stays_open_and_gets_nothing_while_printers_off(self):
        self.features(EVERYTHING)
        token = ensure_print_agent_token(self.tenant)
        PrintAgent.objects.create(tenant=self.tenant, agent_id="counter-mac")
        PrintJob.objects.create(
            tenant=self.tenant, kind=PrintJob.Kind.BILL, status=PrintJob.Status.PENDING,
            payload={"x": 1},
        )
        self.features(_off("hardware.print"))
        agent = APIClient()
        agent.credentials(
            HTTP_AUTHORIZATION=f"PrintAgent {token}",
            HTTP_X_TENANT_SLUG=self.tenant.slug,
        )
        res = agent.get("/api/v1/print-jobs/?agent_id=counter-mac")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"], [])
        # The known app did not turn Printers back on (auto-on is for NEW apps only).
        self.tenant.refresh_from_db()
        self.assertFalse(self.tenant.has_feature("hardware.print"))
        # Staff job list is printer management.
        self.assert_module_off(self.call("GET", "/api/v1/print-jobs/"), "hardware.print")


# --- per-field PATCH of shop settings ----------------------------------------------------------


class SettingsPatchGateTests(_Shop, TestCase):
    slug = "gatesettings"

    def patch(self, body):
        return self.call("PATCH", "/api/v1/tenant/settings/", body)

    def test_shop_profile_off_refuses_profile_fields_only(self):
        self.features(_off("settings.shop_profile"))
        for body in (
            {"bill_footer": "x"},
            {"gstin": ""},
            {"tokens_enabled": True},
            {"packing_charge_enabled": True},
            {"prices_include_tax": True},
            {"upi_vpa": "shop@upi"},
            {"public_page": {"tagline": "Hi"}},
        ):
            with self.subTest(body=body):
                self.assert_module_off(self.patch(body), "settings.shop_profile")
        self.assertEqual(self.patch({"waiters_can_bill": False}).status_code, 200)
        self.assertEqual(self.call("GET", "/api/v1/tenant/settings/").status_code, 200)

    def test_staff_field(self):
        self.features(_off("core.staff"))
        self.assert_module_off(self.patch({"waiters_can_bill": False}), "core.staff")
        self.features(EVERYTHING)
        self.assertEqual(self.patch({"waiters_can_bill": False}).status_code, 200)

    def test_bill_printing_is_superadmin_only_and_not_behind_printers(self):
        # quick-bill.md § Printing when a bill is paid (2026-10-29): the shop can't PATCH it with
        # Printers on or off; superadmin sets it either way.
        for keys in (EVERYTHING, _off("hardware.print")):
            self.features(keys)
            res = self.patch({"paid_bill_print": "on_request"})
            self.assertEqual(res.status_code, 403, res.content)
            self.assertEqual(res.data["error"]["code"], "managed_by_support")
        ops = User.objects.create_superuser(
            email="ops@gates.test", password="ops-pass-12345", tenant=ensure_platform_tenant(),
            login_name="opsgates",
        )
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=ops).key}")
        res = client.patch(
            f"/api/v1/ops/tenants/{self.tenant.id}/bill-printing/",
            {"paid_bill_print": "on_request"},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.paid_bill_print, "on_request")

    def test_manager_pin_is_superadmin_only_with_shop_profile_on_or_off(self):
        # manager-approval.md § Shop setting (2026-10-30): refused before any switch check.
        for keys in (EVERYTHING, _off("settings.shop_profile")):
            self.features(keys)
            for body in ({"manager_pin_required": False}, {"manager_pin_skip": ["reprint"]}):
                with self.subTest(keys=len(keys), body=body):
                    res = self.patch(body)
                    self.assertEqual(res.status_code, 403, res.content)
                    self.assertEqual(res.data["error"]["code"], "managed_by_support")
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.manager_pin_required)

    def test_mixed_body_refused_whole_nothing_saved(self):
        self.features(_off("core.staff"))
        res = self.patch({"bill_footer": "New footer", "waiters_can_bill": False})
        self.assert_module_off(res, "core.staff")
        self.tenant.refresh_from_db()
        self.assertNotEqual(self.tenant.bill_footer, "New footer")


# --- behaviour when off ---------------------------------------------------------------------------


class TaxOffTests(_Shop, TestCase):
    """Tax (GST) off → new bills charge no GST, print as Bill of supply, BS series."""

    slug = "gatetax"

    def test_new_bill_is_bill_of_supply_with_no_gst(self):
        self.features(EVERYTHING)
        with_gst = self.sale().data["data"]["invoice"]
        self.assertEqual(with_gst["document_type"], "tax_invoice")
        self.assertEqual(D(with_gst["tax_amount"]), D("5.00"))

        self.features(_off("settings.tax"))
        res = self.sale()
        inv = Invoice.objects.get(pk=res.data["data"]["invoice"]["id"])
        self.assertEqual(inv.document_type, Invoice.DocumentType.BILL_OF_SUPPLY)
        self.assertEqual(inv.tax_amount, D("0.00"))
        self.assertEqual(inv.total, D("100.00"))
        self.assertIn("BS", inv.number)
        receipt = build_receipt(tenant=self.tenant, invoice=inv)
        self.assertEqual(receipt["document_type"], "bill_of_supply")
        self.assertEqual(receipt["tax_summary"], [])
        self.assertEqual(receipt["tax_amount"], "0.00")
        self.assertTrue(all(line["tax_rate"] is None for line in receipt["lines"]))

        # The bill closed with GST never changes, whatever the switch says now.
        old = Invoice.objects.get(pk=with_gst["id"])
        self.assertEqual(old.document_type, Invoice.DocumentType.TAX_INVOICE)
        self.assertEqual(old.tax_amount, D("5.00"))
        old_receipt = build_receipt(tenant=self.tenant, invoice=old)
        self.assertEqual(old_receipt["document_type"], "tax_invoice")
        self.assertTrue(old_receipt["tax_summary"])

        # And the Bill of supply stays one after Tax is back on.
        self.features(EVERYTHING)
        inv.refresh_from_db()
        self.assertEqual(inv.document_type, Invoice.DocumentType.BILL_OF_SUPPLY)
        self.assertEqual(build_receipt(tenant=self.tenant, invoice=inv)["document_type"], "bill_of_supply")

    def test_open_bill_and_previews_match_no_gst(self):
        self.features(_off("settings.tax"))
        res = self.sale(action="bill")
        inv = res.data["data"]["invoice"]
        self.assertEqual(inv["document_type"], "bill_of_supply")
        self.assertEqual(D(inv["tax_amount"]), D("0.00"))
        # An order not billed yet: the open-orders / bill previews price it the same way.
        made = self.call("POST", "/api/v1/orders/", {"table_label": "Takeaway"})
        order_id = made.data["data"]["id"]
        self.call(
            "POST", f"/api/v1/orders/{order_id}/lines/",
            {"menu_item_id": str(self.tea.id), "quantity": "1"},
        )
        preview = self.call("GET", f"/api/v1/orders/{order_id}/bill-preview/")
        self.assertEqual(preview.status_code, 200, preview.content)
        self.assertEqual(D(preview.data["data"]["tax_amount"]), D("0.00"))
        self.assertEqual(D(preview.data["data"]["total"]), D("100.00"))
        rows = self.call("GET", "/api/v1/orders/open/").data["data"]
        row = next(r for r in rows if str(r["id"]) == str(order_id))
        self.assertEqual(D(row["bill_preview"]["tax_amount"]), D("0.00"))
        receipt = self.call("GET", f"/api/v1/billing/invoices/{inv['id']}/receipt/")
        self.assertEqual(receipt.data["data"]["tax_summary"], [])
        self.assertEqual(receipt.data["data"]["document_type"], "bill_of_supply")
        # The menu tax picker still reads tax profiles.
        self.assertEqual(self.call("GET", "/api/v1/tax-profiles/").status_code, 200)


class PrintersOffTests(_Shop, TestCase):
    """Printers off → no PrintJob of any kind; the browser receipt keeps working."""

    slug = "gateprint"

    def setUp(self):
        super().setUp()
        Tenant.objects.filter(pk=self.tenant.pk).update(
            print_kot_on_send=True, print_bill_on_close=True
        )
        self.tenant.refresh_from_db()
        PrintAgent.objects.get_or_create(tenant=self.tenant, agent_id="counter")
        update_branch_print_settings(tenant=self.tenant, cash_drawer_enabled=True)

    def kinds(self) -> set[str]:
        return set(PrintJob.objects.for_tenant(self.tenant).values_list("kind", flat=True))

    def test_printers_on_queues_jobs(self):
        self.features(EVERYTHING)
        self.sale()  # cash: KOT (kitchen in use) + bill + drawer kick
        self.assertTrue({PrintJob.Kind.BILL, PrintJob.Kind.DRAWER_KICK} <= self.kinds())

    def test_printers_off_queues_nothing(self):
        self.features(_off("hardware.print"))
        res = self.sale()
        inv_id = res.data["data"]["invoice"]["id"]
        made = self.call("POST", "/api/v1/orders/", {"table_label": "Takeaway"})
        self.assertEqual(made.status_code, 201, made.content)
        order = SimpleNamespace(id=made.data["data"]["id"])
        add = self.call(
            "POST", f"/api/v1/orders/{order.id}/lines/",
            {"menu_item_id": str(self.tea.id), "quantity": "1"},
        )
        self.assertIn(add.status_code, (200, 201), add.content)
        send = self.call("POST", f"/api/v1/orders/{order.id}/send-kitchen/")
        self.assertEqual(send.status_code, 200, send.content)
        z = enqueue_z_report_if_enabled(
            tenant=self.tenant, z_report=SimpleNamespace(snapshot={}, branch_id=None)
        )
        kick = enqueue_drawer_kick(tenant=self.tenant, reason="no_sale")
        self.assertIsNone(z)
        self.assertIsNone(kick)
        self.assertEqual(self.kinds(), set())

        # Browser print: the original is claimed once, then it is a duplicate.
        first = self.call("POST", f"/api/v1/billing/invoices/{inv_id}/receipt/print/")
        self.assertEqual(first.status_code, 200, first.content)
        self.assertTrue(first.data["meta"]["claimed"])
        again = self.call("GET", f"/api/v1/billing/invoices/{inv_id}/receipt/")
        self.assertTrue(again.data["data"]["is_duplicate"])
        # "Print on the printer" says: no bill printer → use the receipt page.
        to_printer = self.call("POST", f"/api/v1/billing/invoices/{inv_id}/print/")
        self.assertEqual(to_printer.status_code, 409, to_printer.content)
        self.assertEqual(to_printer.data["error"]["code"], "no_bill_printer")
        # Printer management is refused; the POS print gate read is not.
        self.assert_module_off(self.call("POST", "/api/v1/print-jobs/drawer/open/", {"reason": "x"}), "hardware.print")
        self.assertEqual(self.call("GET", "/api/v1/print-jobs/settings/").status_code, 200)
        self.assertEqual(self.kinds(), set())

    def test_reprint_with_printers_off_is_browser_only(self):
        self.features(_off("hardware.print"))
        inv_id = self.sale().data["data"]["invoice"]["id"]
        self.call("POST", f"/api/v1/billing/invoices/{inv_id}/receipt/print/")
        res = self.call("POST", f"/api/v1/billing/invoices/{inv_id}/reprint/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIsNone(res.data["meta"]["print_job_id"])
        self.assertEqual(self.kinds(), set())


class KitchenInUseTests(_Shop, TestCase):
    slug = "gatekitchen"

    def test_matrix(self):
        base = _off("orders.kds")
        for kot, printers, kds, expected in (
            (False, False, False, False),
            (True, False, False, False),  # KOT setting alone prints nothing without Printers
            (True, True, False, True),
            (False, True, False, False),
            (False, False, True, True),
            (True, False, True, True),
        ):
            with self.subTest(kot=kot, printers=printers, kds=kds):
                keys = set(base)
                if not printers:
                    keys = apply_toggle(keys, "hardware.print", False)
                if kds:
                    keys = apply_toggle(keys, "orders.kds", True)
                self.features(keys)
                Tenant.objects.filter(pk=self.tenant.pk).update(print_kot_on_send=kot)
                self.tenant.refresh_from_db()
                self.assertEqual(kitchen_in_use(self.tenant), expected)


class DayReportOmissionTests(_Shop, TestCase):
    slug = "gateday"
    MODULE_KEYS = {
        "staff.shifts": ("shifts_started", "shifts_open_now", "shift_hours"),
        "tables.floor": ("occupied_tables",),
        "inventory.stock": ("low_stock_count", "low_stock_sample"),
    }

    def test_keys_follow_switches(self):
        self.features(EVERYTHING)
        data = self.call("GET", "/api/v1/reporting/day/").data["data"]
        for keys in self.MODULE_KEYS.values():
            for k in keys:
                self.assertIn(k, data)
        for module, keys in self.MODULE_KEYS.items():
            with self.subTest(module=module):
                self.features(_off(module))
                data = self.call("GET", "/api/v1/reporting/day/").data["data"]
                for k in keys:
                    self.assertNotIn(k, data)
                self.assertIn("sales_total", data)


class OrderOnTableTests(_Shop, TestCase):
    slug = "gatetable"

    def test_order_with_table_refused_when_tables_off(self):
        self.features(EVERYTHING)
        table = create_table(tenant=self.tenant, code="T1", name="T1", capacity=2)
        self.features(_off("tables.floor"))
        res = self.call("POST", "/api/v1/orders/", {"table_id": str(table.id)})
        self.assert_module_off(res, "tables.floor")
        self.assertFalse(Order.objects.for_tenant(self.tenant).exists())
        table.refresh_from_db()
        self.assertEqual(table.status, Table.Status.FREE)
        # Takeaway still works.
        res = self.call("POST", "/api/v1/orders/", {"table_label": "Takeaway"})
        self.assertEqual(res.status_code, 201, res.content)


class KitchenRoleTests(_Shop, TestCase):
    slug = "gatekrole"

    def test_kitchen_role_needs_kitchen_screen(self):
        body = {"username": "cook1", "password": "pass12345", "role": "kitchen"}
        self.features(_off("orders.kds"))
        res = self.call("POST", "/api/v1/staff/", body)
        self.assertEqual(res.status_code, 400, res.content)
        self.assertEqual(res.data["error"]["code"], "staff_error")
        self.assertIn("Kitchen screen", res.data["error"]["message"])
        self.features(EVERYTHING)
        self.assertEqual(self.call("POST", "/api/v1/staff/", body).status_code, 201)


class DemoSeedFollowsSwitchesTests(TestCase):
    def test_basic_seeds_no_tables_stock_supplier_or_kitchen_login(self):
        t = provision_trial_tenant(
            slug="seedbasic", name="Seed Basic", owner_email="o@seedbasic.test",
            password="pass12345", preset="basic",
        )
        self.assertTrue(MenuItem.objects.for_tenant(t).exists())
        self.assertFalse(Table.objects.for_tenant(t).exists())
        self.assertFalse(StockItem.objects.for_tenant(t).exists())
        self.assertFalse(Supplier.objects.for_tenant(t).exists())
        self.assertFalse(User.objects.filter(tenant=t, role=User.Role.KITCHEN).exists())

    def test_everything_seeds_all(self):
        t = provision_trial_tenant(
            slug="seedall", name="Seed All", owner_email="o@seedall.test",
            password="pass12345", preset="everything",
        )
        self.assertTrue(Table.objects.for_tenant(t).exists())
        self.assertTrue(StockItem.objects.for_tenant(t).exists())
        self.assertTrue(Supplier.objects.for_tenant(t).exists())
        self.assertTrue(User.objects.filter(tenant=t, role=User.Role.KITCHEN).exists())

    def test_stock_without_purchasing_seeds_no_supplier(self):
        t = provision_trial_tenant(
            slug="seedstock", name="Seed Stock", owner_email="o@seedstock.test",
            password="pass12345", features={"inventory.stock", "billing.pos"},
        )
        self.assertTrue(StockItem.objects.for_tenant(t).exists())
        self.assertFalse(Supplier.objects.for_tenant(t).exists())

    def test_public_page_has_no_menu_while_menu_off(self):
        from apps.core.shop_page import public_page_payload

        t = provision_trial_tenant(
            slug="seedpage", name="Seed Page", owner_email="o@seedpage.test",
            password="pass12345", preset="basic",
        )
        self.assertTrue(public_page_payload(t)["categories"])
        set_tenant_features(t, apply_toggle(features_for_preset("basic"), "catalog.menu", False))
        t.refresh_from_db()
        self.assertEqual(public_page_payload(t)["categories"], [])


# --- end to end: a Basic shop's day and an Everything shop's day ---------------------------------


class _DayFlow(_Shop):
    """Login → quick sale cash + UPI → browser print → unpaid → settle → bills → refund →
    reports → staff → shop profile → tax. Records every status; none may be 403."""

    def run_day(self):
        statuses: list[tuple[str, str, int]] = []

        def hit(method, path, body=None, expect=None):
            res = self.call(method, path, body)
            statuses.append((method, path, res.status_code))
            if expect is not None:
                self.assertEqual(res.status_code, expect, (method, path, res.content))
            return res

        login = APIClient().post(
            "/api/v1/auth/login/",
            {"email": f"owner@{self.tenant.slug}.test", "password": "pass12345"},
            format="json",
            HTTP_X_TENANT_SLUG=self.tenant.slug,
        )
        self.assertEqual(login.status_code, 200, login.content)
        for path in (
            "/api/v1/tenant/me/", "/api/v1/auth/me/", "/api/v1/tenant/settings/",
            "/api/v1/print-jobs/settings/", "/api/v1/tax-profiles/", "/api/v1/branches/",
            "/api/v1/onboarding/", "/api/v1/catalog/categories/", "/api/v1/catalog/items/",
            "/api/v1/catalog/items/top/", "/api/v1/orders/open/",
            "/api/v1/billing/invoices/unpaid/", "/api/v1/reporting/staff/me/",
        ):
            hit("GET", path, expect=200)

        cash = self.sale(method="cash").data["data"]["invoice"]
        statuses.append(("POST", "quick-sale cash", 201))
        upi = self.sale(method="upi").data["data"]["invoice"]
        statuses.append(("POST", "quick-sale upi", 201))
        hit("POST", f"/api/v1/billing/invoices/{cash['id']}/receipt/print/", expect=200)
        hit("GET", f"/api/v1/billing/invoices/{cash['id']}/receipt/", expect=200)
        hit("POST", f"/api/v1/billing/invoices/{upi['id']}/reprint/", expect=200)

        unpaid = self.sale(action="bill").data["data"]["invoice"]
        statuses.append(("POST", "quick-sale bill", 201))
        listed = hit("GET", "/api/v1/billing/invoices/unpaid/", expect=200).data["data"]
        self.assertIn(unpaid["id"], [str(row["id"]) for row in listed])
        hit("POST", f"/api/v1/billing/invoices/{unpaid['id']}/settle/", {"method": "cash"}, expect=200)

        bills = hit("GET", "/api/v1/billing/invoices/?status=closed", expect=200).data["data"]
        self.assertGreaterEqual(len(bills), 3)
        hit(
            "POST", f"/api/v1/billing/invoices/{cash['id']}/credit-notes/",
            {"mode": "full", "reason_code": "quality", "refund_method": "cash"}, expect=201,
        )
        hit("GET", "/api/v1/billing/credit-notes/", expect=200)

        hit("GET", "/api/v1/reporting/day/", expect=200)
        hit("GET", "/api/v1/reporting/staff/", expect=200)
        hit("GET", "/api/v1/reporting/service-speed/", expect=200)

        new = hit(
            "POST", "/api/v1/staff/",
            {"username": f"cash{self.tenant.slug}", "password": "pass12345", "role": "cashier"},
            expect=201,
        ).data["data"]
        hit("POST", f"/api/v1/staff/{new['id']}/password/", {"password": "newpass123"}, expect=200)
        hit(
            "PATCH", "/api/v1/tenant/settings/",
            {"bill_footer": "Thank you", "waiters_can_bill": True}, expect=200,
        )
        hit(
            "POST", "/api/v1/tax-profiles/",
            {"code": "gst_12_day", "name": "GST 12", "rate_percent": "12.00"}, expect=201,
        )
        self.assertFalse([s for s in statuses if s[2] == 403], statuses)
        return statuses


class BasicShopDayTests(_DayFlow, TestCase):
    slug = "gatebasic"
    preset = "basic"

    def test_basic_shop_runs_a_full_day_without_403(self):
        self.run_day()
        # Basic keeps GST (Tax is core) and no print job is ever queued (no Printers).
        bill = Invoice.objects.for_tenant(self.tenant).filter(status="closed").first()
        self.assertEqual(bill.document_type, Invoice.DocumentType.TAX_INVOICE)
        self.assertFalse(PrintJob.objects.for_tenant(self.tenant).exists())
        day = self.call("GET", "/api/v1/reporting/day/").data["data"]
        for key in ("occupied_tables", "low_stock_count", "shifts_started"):
            self.assertNotIn(key, day)


class EverythingShopDayTests(_DayFlow, TestCase):
    slug = "gateall"
    preset = "everything"

    def test_everything_shop_day_and_every_module_screen(self):
        self.run_day()
        for path in (
            "/api/v1/tables/", "/api/v1/tables/floor/", "/api/v1/tables/reservations/",
            "/api/v1/orders/kds/", "/api/v1/print-jobs/agents/", "/api/v1/print-jobs/stations/",
            "/api/v1/cashdesk/sessions/current/", "/api/v1/cashdesk/z-reports/",
            "/api/v1/inventory/items/", "/api/v1/inventory/low-stock/summary/",
            "/api/v1/production/recipes/", "/api/v1/inventory/suppliers/",
            "/api/v1/inventory/purchase-orders/", "/api/v1/inventory/receives/",
            "/api/v1/inventory/waste/", "/api/v1/inventory/transfers/",
            "/api/v1/shifts/me/", "/api/v1/shifts/", "/api/v1/shifts/report/?date=2026-10-01",
            "/api/v1/biometric/devices/", "/api/v1/audit/logs/",
            "/api/v1/reporting/item-profit/",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.call("GET", path).status_code, 200, path)
        day = self.call("GET", "/api/v1/reporting/day/").data["data"]
        for key in ("occupied_tables", "low_stock_count", "shifts_started", "shift_hours"):
            self.assertIn(key, day)
        clock = self.call("POST", "/api/v1/shifts/clock-in/")
        self.assertIn(clock.status_code, (200, 201), clock.content)
