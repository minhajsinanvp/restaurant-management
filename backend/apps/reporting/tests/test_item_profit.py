"""Item profit report — docs/v2/types/reporting.md § Item profit."""
from __future__ import annotations

from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.billing.models import InvoiceLine
from apps.billing.services import (
    add_invoice_line,
    close_invoice,
    create_invoice,
    discard_open_invoice,
    record_payment,
    set_invoice_pricing,
)
from apps.catalog.services import add_variant, create_category, create_menu_item
from apps.core.branch_services import create_branch, ensure_default_branch
from apps.core.models import PlanFeature, User
from apps.core.services import provision_trial_tenant
from apps.inventory.services import create_stock_item
from apps.production.models import ProductionRecipeLine
from apps.reporting.item_profit import build_item_profit_report

D = Decimal


def _line(t, item, stock, qty, variant=None, low=None, high=None):
    """One Production recipe line (range defaults to the normal amount)."""
    return ProductionRecipeLine.objects.create(
        tenant=t, menu_item=item, variant=variant, stock_item=stock,
        qty_min=D(low or qty), qty_normal=D(qty), qty_max=D(high or qty),
    )


class ItemProfitReportTests(TestCase):
    slug = "profitcafe"

    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug=cls.slug,
            name="Profit Cafe",
            owner_email=f"owner@{cls.slug}.test",
            password="pass12345",
            seed_demo=False,
        )
        t = cls.tenant
        PlanFeature.objects.update_or_create(
            plan=t.plan, feature_key="tenant.branches", defaults={"enabled": True}
        )
        cls.main = ensure_default_branch(tenant=t)
        cls.east = create_branch(tenant=t, code="east", name="East")
        cls.owner = User.objects.get(tenant=t, role=User.Role.OWNER)
        cls.manager = User.objects.create_user(
            tenant=t, login_name="manny", password="pass12345", role=User.Role.MANAGER
        )
        cls.cashier = User.objects.create_user(
            tenant=t, login_name="cashy", password="pass12345", role=User.Role.CASHIER
        )

        chicken = create_stock_item(tenant=t, name="Chicken", unit="kg", cost_per_unit=D("300.00"))
        rice = create_stock_item(tenant=t, name="Rice", unit="kg", cost_per_unit=D("80.00"))
        masala = create_stock_item(tenant=t, name="Masala", unit="kg")  # no cost yet
        oil = create_stock_item(tenant=t, name="Oil", unit="L")  # no cost yet

        cat = create_category(tenant=t, name="Mains")
        cls.alfaham = create_menu_item(tenant=t, category=cat, name="Alfaham", base_price=D("400"))
        cls.full = add_variant(tenant=t, item=cls.alfaham, name="Full", price=D("400"))
        cls.quarter = add_variant(
            tenant=t, item=cls.alfaham, name="Quarter", price=D("120"), recipe_share=D("0.25")
        )
        _line(t, cls.alfaham, chicken, "1.000")
        cls.biryani = create_menu_item(tenant=t, category=cat, name="Biryani", base_price=D("220"))
        _line(t, cls.biryani, chicken, "0.250")
        _line(t, cls.biryani, rice, "0.200")
        cls.curry = create_menu_item(tenant=t, category=cat, name="Curry", base_price=D("150"))
        _line(t, cls.curry, chicken, "0.200")
        _line(t, cls.curry, oil, "0.020")
        _line(t, cls.curry, masala, "0.050")
        cls.tea = create_menu_item(tenant=t, category=cat, name="Tea", base_price=D("20"))

        cls._bill(cls.main, [(cls.alfaham, cls.full, "2"), (cls.alfaham, cls.quarter, "4")])
        cls._bill(cls.main, [(cls.biryani, None, "3")], discount_pct=D("10"))
        cls._bill(cls.main, [(cls.curry, None, "1"), (cls.tea, None, "5")])
        cls._bill(cls.east, [(cls.biryani, None, "1")])
        # Open and voided bills never count.
        open_bill = create_invoice(tenant=t, branch=cls.main)
        add_invoice_line(tenant=t, invoice=open_bill, menu_item=cls.tea, quantity=D("50"))
        void_bill = create_invoice(tenant=t, branch=cls.main)
        add_invoice_line(tenant=t, invoice=void_bill, menu_item=cls.biryani, quantity=D("50"))
        discard_open_invoice(tenant=t, invoice=void_bill)
        # Reports › Profit per item follows Stock (plan-modules.md § Server gating map). On
        # after the sales above, so they are not refused by the stock check.
        PlanFeature.objects.update_or_create(
            plan=t.plan, feature_key="inventory.stock", defaults={"enabled": True}
        )

        # Another shop with its own sales of the same menu — never in this report.
        cls.other = provision_trial_tenant(
            slug=f"{cls.slug}2", name="Other", owner_email=f"owner@{cls.slug}2.test",
            password="pass12345", seed_demo=False,
        )
        ocat = create_category(tenant=cls.other, name="Mains")
        oitem = create_menu_item(tenant=cls.other, category=ocat, name="Biryani", base_price=D("220"))
        cls._bill(None, [(oitem, None, "9")], tenant=cls.other)
        PlanFeature.objects.update_or_create(
            plan=cls.other.plan, feature_key="inventory.stock", defaults={"enabled": True}
        )

    @classmethod
    def _bill(cls, branch, lines, *, discount_pct=None, tenant=None):
        t = tenant or cls.tenant
        inv = create_invoice(tenant=t, branch=branch)
        for item, variant, qty in lines:
            add_invoice_line(tenant=t, invoice=inv, menu_item=item, variant=variant, quantity=D(qty))
        if discount_pct is not None:
            set_invoice_pricing(
                tenant=t, invoice=inv, discount_type="percent", discount_value=discount_pct,
                discount_reason="Regular",
            )
        inv.refresh_from_db()
        record_payment(tenant=t, invoice=inv, method="cash", amount=inv.total)
        return close_invoice(tenant=t, invoice=inv)

    def setUp(self):
        self.client = APIClient()

    def _get(self, query="", user=None, slug=None, path="/api/v1/reporting/item-profit/"):
        token, _ = Token.objects.get_or_create(user=user or self.owner)
        return self.client.get(
            f"{path}{query}",
            HTTP_X_TENANT_SLUG=slug or self.slug,
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )

    @staticmethod
    def _key(row):
        return (row["name"], row["variant_name"])

    # --- maths -------------------------------------------------------------------------

    def test_rows_costs_and_order(self):
        report = build_item_profit_report(tenant=self.tenant)
        rows = report["items"]
        self.assertEqual(
            [self._key(r) for r in rows],
            [("Biryani", ""), ("Alfaham", "Full"), ("Alfaham", "Quarter"), ("Curry", ""), ("Tea", "")],
        )
        by = {self._key(r): r for r in rows}

        full = by[("Alfaham", "Full")]
        self.assertEqual(full["menu_item_id"], self.alfaham.id)
        self.assertEqual(full["variant_id"], self.full.id)
        self.assertEqual(
            (full["quantity"], full["revenue"], full["unit_cost"], full["cost"], full["profit"], full["margin_pct"]),
            (D("2"), D("800.00"), D("300.00"), D("600.00"), D("200.00"), D("25.0")),
        )
        self.assertEqual((full["cost_status"], full["missing_costs"]), ("ok", []))

        quarter = by[("Alfaham", "Quarter")]  # size share 0.25 of a 300.00 recipe
        self.assertEqual(
            (quarter["quantity"], quarter["revenue"], quarter["unit_cost"], quarter["cost"], quarter["profit"], quarter["margin_pct"]),
            (D("4"), D("480.00"), D("75.00"), D("300.00"), D("180.00"), D("37.5")),
        )

        biryani = by[("Biryani", "")]  # 0.25 × 300 + 0.2 × 80; both branches
        self.assertIsNone(biryani["variant_id"])
        self.assertEqual(
            (biryani["quantity"], biryani["revenue"], biryani["unit_cost"], biryani["cost"], biryani["profit"], biryani["margin_pct"]),
            (D("4"), D("814.00"), D("91.00"), D("364.00"), D("450.00"), D("55.3")),
        )

        curry = by[("Curry", "")]
        self.assertEqual(curry["cost_status"], "missing_cost")
        self.assertEqual(curry["missing_costs"], ["Masala", "Oil"])
        self.assertEqual(curry["revenue"], D("150.00"))
        self.assertEqual(
            (curry["unit_cost"], curry["cost"], curry["profit"], curry["margin_pct"]), (None,) * 4
        )

        tea = by[("Tea", "")]
        self.assertEqual((tea["cost_status"], tea["missing_costs"]), ("no_recipe", []))
        self.assertEqual((tea["quantity"], tea["revenue"]), (D("5"), D("100.00")))
        self.assertEqual((tea["unit_cost"], tea["cost"], tea["profit"], tea["margin_pct"]), (None,) * 4)

        self.assertEqual(
            report["totals"],
            {
                "revenue": D("2344.00"),
                "costed_revenue": D("2094.00"),
                "cost": D("1264.00"),
                "profit": D("830.00"),
                "margin_pct": D("39.6"),
            },
        )
        self.assertEqual(report["branch_scope"], "all")
        self.assertIsNone(report["branch"])
        self.assertEqual(report["currency_code"], "INR")

    def test_revenue_is_line_taxable_value_after_discounts(self):
        """10 % bill discount on 3 × 220: revenue 594.00, not 660 and not incl. GST."""
        report = build_item_profit_report(tenant=self.tenant, branch=self.main)
        biryani = next(r for r in report["items"] if r["name"] == "Biryani")
        self.assertEqual(biryani["revenue"], D("594.00"))
        stored = sum(
            InvoiceLine.objects.for_tenant(self.tenant)
            .filter(menu_item=self.biryani, invoice__branch=self.main, invoice__status="closed")
            .values_list("taxable_value", flat=True),
            D("0"),
        )
        self.assertEqual(biryani["revenue"], stored)
        self.assertEqual(biryani["profit"], D("594.00") - D("273.00"))

    def test_branch_scope(self):
        east = build_item_profit_report(tenant=self.tenant, branch=self.east)
        self.assertEqual(east["branch_scope"], "branch")
        self.assertEqual(east["branch"]["code"], "east")
        self.assertEqual([self._key(r) for r in east["items"]], [("Biryani", "")])
        row = east["items"][0]
        self.assertEqual((row["quantity"], row["revenue"], row["cost"], row["profit"]), (D("1"), D("220.00"), D("91.00"), D("129.00")))
        self.assertEqual(east["totals"]["margin_pct"], D("58.6"))

    def test_todays_recipe_and_share_are_used(self):
        type(self.quarter).objects.filter(pk=self.quarter.pk).update(recipe_share=D("0.3"))
        report = build_item_profit_report(tenant=self.tenant)
        quarter = next(r for r in report["items"] if r["variant_name"] == "Quarter")
        self.assertEqual((quarter["unit_cost"], quarter["cost"]), (D("90.00"), D("360.00")))

    def test_usable_pct_raises_the_cost(self):
        """Chicken ₹300 at 75 % usable = ₹400 a usable kg (production-vs-sales.md)."""
        from apps.inventory.models import StockItem

        StockItem.objects.filter(tenant=self.tenant, name="Chicken").update(usable_pct=D("75"))
        report = build_item_profit_report(tenant=self.tenant)
        full = next(r for r in report["items"] if r["variant_name"] == "Full")
        self.assertEqual(full["unit_cost"], D("400.00"))

    def test_own_size_recipe_and_other_cost(self):
        from apps.inventory.models import StockItem
        from apps.production.models import ProductionDish

        chicken = StockItem.objects.get(tenant=self.tenant, name="Chicken")
        _line(self.tenant, self.alfaham, chicken, "0.300", variant=self.quarter)  # own: not 0.25
        ProductionDish.objects.create(
            tenant=self.tenant, menu_item=self.alfaham, extra_cost_per_sale=D("8.00")
        )
        report = build_item_profit_report(tenant=self.tenant)
        by_size = {r["variant_name"]: r for r in report["items"] if r["name"] == "Alfaham"}
        # Quarter: own 0.3 kg × 300 = 90 + other 8 × share 0.25 = 2 → 92.
        self.assertEqual(by_size["Quarter"]["unit_cost"], D("92.00"))
        # Full: base 1 kg × 300 + 8 → 308.
        self.assertEqual(by_size["Full"]["unit_cost"], D("308.00"))

    def test_empty_period(self):
        from datetime import date

        report = build_item_profit_report(tenant=self.tenant, day=date(2020, 1, 1))
        self.assertEqual(report["items"], [])
        self.assertEqual(
            report["totals"],
            {"revenue": D("0.00"), "costed_revenue": D("0.00"), "cost": D("0.00"), "profit": D("0.00"), "margin_pct": None},
        )

    def test_fixed_number_of_queries(self):
        with self.assertNumQueries(3):
            build_item_profit_report(tenant=self.tenant, branch=self.main)
        with self.assertNumQueries(3):
            build_item_profit_report(tenant=self.tenant)
        cat = self.tea.category
        items = [
            create_menu_item(tenant=self.tenant, category=cat, name=f"Snack {n}", base_price=D("10"))
            for n in range(12)
        ]
        self._bill(self.main, [(item, None, "1") for item in items])
        with self.assertNumQueries(3):
            report = build_item_profit_report(tenant=self.tenant)
        self.assertEqual(len(report["items"]), 17)

    # --- API -----------------------------------------------------------------------------

    def test_api_shape_and_strings(self):
        res = self._get()
        self.assertEqual(res.status_code, 200, res.data)
        data = res.json()["data"]
        self.assertEqual(
            set(data), {"date_from", "date_to", "timezone", "currency_code", "branch", "branch_scope", "items", "totals"}
        )
        self.assertEqual(data["date_from"], data["date_to"])
        first = data["items"][0]
        self.assertEqual(
            first,
            {
                "menu_item_id": str(self.biryani.id),
                "variant_id": None,
                "name": "Biryani",
                "variant_name": "",
                "quantity": "4.000",
                "revenue": "814.00",
                "unit_cost": "91.00",
                "cost": "364.00",
                "profit": "450.00",
                "margin_pct": "55.3",
                "cost_status": "ok",
                "missing_costs": [],
            },
        )
        quarter = next(r for r in data["items"] if r["variant_name"] == "Quarter")
        self.assertEqual(quarter["variant_id"], str(self.quarter.id))
        tea = data["items"][-1]
        self.assertEqual((tea["unit_cost"], tea["margin_pct"], tea["cost_status"]), (None, None, "no_recipe"))
        self.assertEqual(
            data["totals"],
            {"revenue": "2344.00", "costed_revenue": "2094.00", "cost": "1264.00", "profit": "830.00", "margin_pct": "39.6"},
        )

        today = data["date_to"]
        ranged = self._get(f"?from={today}&to={today}&branch=east").json()["data"]
        self.assertEqual(ranged["branch"]["code"], "east")
        self.assertEqual([r["name"] for r in ranged["items"]], ["Biryani"])
        self.assertEqual(self._get(f"?date={today}").json()["data"]["totals"], data["totals"])

        for bad in ("date=nope", "branch=nope", f"from={today}&to=2000-01-01", "from=2000-01-01&to=2001-01-01"):
            with self.subTest(bad=bad):
                res = self._get(f"?{bad}")
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.json()["error"]["code"], "validation_error")

    def test_query_count_does_not_grow_with_items(self):
        with CaptureQueriesContext(connection) as before:
            self._get()
        cat = self.tea.category
        items = [
            create_menu_item(tenant=self.tenant, category=cat, name=f"Dish {n}", base_price=D("10"))
            for n in range(8)
        ]
        self._bill(self.main, [(item, None, "2") for item in items])
        with CaptureQueriesContext(connection) as after:
            res = self._get()
        self.assertEqual(len(res.json()["data"]["items"]), 13)
        self.assertEqual(len(before), len(after))

    def test_owner_and_manager_only_like_the_day_report(self):
        self.assertEqual(self._get(user=self.manager).status_code, 200)
        # Same rights as day/: the cashier is refused both.
        self.assertEqual(self._get(user=self.cashier, path="/api/v1/reporting/day/").status_code, 403)
        res = self._get(user=self.cashier)
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "role_forbidden")
        self.assertEqual(
            self.client.get("/api/v1/reporting/item-profit/", HTTP_X_TENANT_SLUG=self.slug).status_code, 401
        )
        other_owner = User.objects.get(tenant=self.other, role=User.Role.OWNER)
        self.assertEqual(self._get(user=other_owner).status_code, 403)
        # The other shop sees only its own sales.
        mine = self._get(user=other_owner, slug=f"{self.slug}2").json()["data"]
        self.assertEqual([(r["name"], r["quantity"]) for r in mine["items"]], [("Biryani", "9.000")])
        self.assertEqual(mine["items"][0]["cost_status"], "no_recipe")
