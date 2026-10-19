"""Staff sales report + my day — docs/v2/types/staff-sales.md."""
from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.billing.models import Payment
from apps.billing.services import (
    add_invoice_line,
    close_invoice,
    create_invoice,
    record_payment,
)
from apps.catalog.models import MenuItem
from apps.core.branch_services import create_branch, ensure_default_branch
from apps.core.models import PlanFeature, User
from apps.core.services import provision_trial_tenant
from apps.orders.models import Order
from apps.orders.services import (
    add_order_line,
    cancel_order,
    create_invoice_from_order,
    create_order,
)
from apps.reporting.services import build_day_report
from apps.reporting.staff_sales import build_my_day, build_staff_report

ZERO = Decimal("0")


class StaffSalesReportTests(TestCase):
    slug = "staffrpt"

    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug=cls.slug, name="Staff Rpt", owner_email=f"owner@{cls.slug}.test", password="pass12345"
        )
        PlanFeature.objects.update_or_create(
            plan=cls.tenant.plan, feature_key="tenant.branches", defaults={"enabled": True}
        )
        cls.main = ensure_default_branch(tenant=cls.tenant)
        cls.east = create_branch(tenant=cls.tenant, code="east", name="East")
        cls.owner = User.objects.get(email=f"owner@{cls.slug}.test")
        cls.waiter = User.objects.get(tenant=cls.tenant, login_name="waiter")
        cls.cashier = User.objects.get(tenant=cls.tenant, login_name="cashier")
        cls.kitchen = User.objects.get(tenant=cls.tenant, login_name="kitchen")
        cls.wally = User.objects.create_user(
            tenant=cls.tenant, login_name="wally", password="pass12345", role=User.Role.WAITER
        )
        cls.biryani = MenuItem.objects.for_tenant(cls.tenant).get(slug="chicken-biryani")

        t = cls.tenant
        # Waiter: A1 billed by the cashier (cash, tip 10), A2 cancelled, A3 still open.
        a1 = cls._order(cls.main, cls.waiter)
        cls.inv_a1 = cls._bill(a1, received_by=cls.cashier, method="cash", tip=Decimal("10.00"))
        a2 = cls._order(cls.main, cls.waiter)
        cancel_order(tenant=t, order=a2, reason="Guest left")
        cls._order(cls.main, cls.waiter)
        # Wally (East): B1 (2 plates) billed and paid by himself (UPI); B3 open; B4 merged.
        b1 = cls._order(cls.east, cls.wally, qty=Decimal("2"))
        cls.inv_b1 = cls._bill(b1, received_by=cls.wally, method="upi")
        cls._order(cls.east, cls.wally)
        b4 = cls._order(cls.east, cls.wally)
        Order.objects.filter(pk=b4.pk).update(status=Order.Status.MERGED)
        # Before staff-sales: an order with nobody recorded, paid by card at the owner's login…
        legacy = cls._order(cls.main, None)
        cls.inv_legacy = cls._bill(legacy, received_by=cls.owner, method="card")
        # …and a direct bill whose payment has nobody recorded either.
        direct = create_invoice(tenant=t, branch=cls.main)
        add_invoice_line(tenant=t, invoice=direct, menu_item=cls.biryani, quantity=Decimal("1"))
        direct.refresh_from_db()
        record_payment(tenant=t, invoice=direct, method="cash", amount=direct.total)
        close_invoice(tenant=t, invoice=direct)
        direct.refresh_from_db()
        cls.inv_direct = direct

        # Another shop with its own staff and sales — must never show up here.
        cls.other = provision_trial_tenant(
            slug=f"{cls.slug}2", name="Other", owner_email=f"owner@{cls.slug}2.test", password="pass12345"
        )
        cls.other_waiter = User.objects.get(tenant=cls.other, login_name="waiter")
        other_item = MenuItem.objects.for_tenant(cls.other).get(slug="chicken-biryani")
        oo = create_order(tenant=cls.other, table_label="X1", taken_by=cls.other_waiter)
        add_order_line(tenant=cls.other, order=oo, menu_item=other_item)
        oo = create_invoice_from_order(tenant=cls.other, order=oo)
        oinv = oo.invoice
        oinv.refresh_from_db()
        record_payment(
            tenant=cls.other, invoice=oinv, method="cash", amount=oinv.total, received_by=cls.other_waiter
        )
        close_invoice(tenant=cls.other, invoice=oinv)

    @classmethod
    def _order(cls, branch, taken_by, qty=Decimal("1")):
        order = create_order(tenant=cls.tenant, table_label="T", branch=branch, taken_by=taken_by)
        add_order_line(tenant=cls.tenant, order=order, menu_item=cls.biryani, quantity=qty)
        return order

    @classmethod
    def _bill(cls, order, *, received_by, method, tip=ZERO):
        order = create_invoice_from_order(tenant=cls.tenant, order=order)
        inv = order.invoice
        inv.refresh_from_db()
        pay = record_payment(
            tenant=cls.tenant, invoice=inv, method=method, amount=inv.total, received_by=received_by
        )
        if tip:
            Payment.objects.filter(pk=pay.pk).update(tip_amount=tip)
        close_invoice(tenant=cls.tenant, invoice=inv)
        inv.refresh_from_db()
        return inv

    def setUp(self):
        self.client = APIClient()

    def _get(self, path, user, slug=None):
        token, _ = Token.objects.get_or_create(user=user)
        return self.client.get(
            path,
            HTTP_X_TENANT_SLUG=slug or self.slug,
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )

    @staticmethod
    def _by_user(rows):
        return {(r["user"]["id"] if r["user"] else None): r for r in rows}

    # --- rows --------------------------------------------------------------------

    def test_rows_split_sales_by_taker_and_money_by_receiver(self):
        report = build_staff_report(tenant=self.tenant)
        rows = report["rows"]
        by = self._by_user(rows)
        self.assertEqual(
            set(by),
            {str(self.waiter.id), str(self.wally.id), str(self.cashier.id), str(self.owner.id), None},
        )

        waiter = by[str(self.waiter.id)]
        self.assertEqual(
            waiter["user"],
            {"id": str(self.waiter.id), "username": "waiter", "role": "waiter", "is_active": True},
        )
        self.assertEqual((waiter["orders"], waiter["cancelled_orders"], waiter["bills"]), (2, 1, 1))
        self.assertEqual(waiter["sales_total"], self.inv_a1.total)
        self.assertEqual(waiter["avg_bill"], self.inv_a1.total)
        self.assertEqual(waiter["tips"], Decimal("10.00"))  # tip follows the bill's taker
        self.assertEqual(waiter["collected_total"], ZERO)  # the cashier took the cash

        wally = by[str(self.wally.id)]
        self.assertEqual((wally["orders"], wally["cancelled_orders"], wally["bills"]), (2, 0, 1))
        self.assertEqual(wally["sales_total"], self.inv_b1.total)
        self.assertEqual(wally["collected"], {"cash": ZERO, "upi": self.inv_b1.total, "card": ZERO})

        cashier = by[str(self.cashier.id)]
        self.assertEqual((cashier["orders"], cashier["bills"], cashier["sales_total"]), (0, 0, ZERO))
        self.assertEqual(cashier["avg_bill"], ZERO)
        self.assertEqual(cashier["collected"]["cash"], self.inv_a1.total)
        self.assertEqual(cashier["collected_total"], self.inv_a1.total)

        owner = by[str(self.owner.id)]
        self.assertEqual(owner["collected"]["card"], self.inv_legacy.total)
        self.assertEqual(owner["bills"], 0)

        unrecorded = by[None]
        self.assertEqual((unrecorded["orders"], unrecorded["bills"]), (1, 2))
        self.assertEqual(unrecorded["sales_total"], self.inv_legacy.total + self.inv_direct.total)
        self.assertEqual(unrecorded["collected"]["cash"], self.inv_direct.total)

        # Sorted by sales desc, then username; "not recorded" last.
        zero_sales = sorted([self.cashier.login_name, self.owner.login_name])
        self.assertEqual(
            [r["user"]["username"] if r["user"] else None for r in rows],
            ["wally", "waiter", *zero_sales, None],
        )
        # Kitchen never took an order or money: no row.
        self.assertNotIn(str(self.kitchen.id), by)

    def test_totals_reconcile_with_day_report(self):
        for branch in (None, self.main, self.east):
            with self.subTest(branch=getattr(branch, "code", "all")):
                staff = build_staff_report(tenant=self.tenant, branch=branch)
                day = build_day_report(tenant=self.tenant, branch=branch)
                totals = staff["totals"]
                self.assertEqual(totals["sales_total"], day["sales_total"])
                self.assertEqual(totals["bills"], day["closed_invoices"])
                self.assertEqual(totals["collected"], day["payments_by_method"])
                self.assertEqual(totals["collected_total"], day["payments_total"])
                self.assertEqual(totals["tips"], day["tips_total"])
                self.assertEqual(
                    totals["orders"], sum(r["orders"] for r in staff["rows"])
                )
        all_totals = build_staff_report(tenant=self.tenant)["totals"]
        self.assertEqual(all_totals["bills"], 4)
        self.assertEqual((all_totals["orders"], all_totals["cancelled_orders"]), (5, 1))

    def test_branch_scope(self):
        report = build_staff_report(tenant=self.tenant, branch=self.east)
        self.assertEqual(report["branch_scope"], "branch")
        self.assertEqual(report["branch"]["code"], "east")
        self.assertEqual([r["user"]["username"] for r in report["rows"]], ["wally"])
        self.assertEqual(report["rows"][0]["orders"], 2)

        main = self._by_user(build_staff_report(tenant=self.tenant, branch=self.main)["rows"])
        self.assertNotIn(str(self.wally.id), main)
        self.assertEqual(main[str(self.waiter.id)]["orders"], 2)

    def test_deactivated_staff_keep_their_row(self):
        User.objects.filter(pk=self.wally.pk).update(is_active=False)
        by = self._by_user(build_staff_report(tenant=self.tenant)["rows"])
        self.assertFalse(by[str(self.wally.id)]["user"]["is_active"])
        self.assertEqual(by[str(self.wally.id)]["bills"], 1)

    def test_other_shops_staff_never_appear(self):
        report = build_staff_report(tenant=self.tenant)
        ids = {r["user"]["id"] for r in report["rows"] if r["user"]}
        self.assertNotIn(str(self.other_waiter.id), ids)
        other = build_staff_report(tenant=self.other)
        self.assertEqual(
            [r["user"]["id"] if r["user"] else None for r in other["rows"]],
            [str(self.other_waiter.id)],
        )
        # Even a stray cross-shop id on a row is folded into "not recorded", never shown.
        stray = Order.objects.for_tenant(self.tenant).filter(
            taken_by=self.wally, status=Order.Status.OPEN
        ).first()
        Order.objects.filter(pk=stray.pk).update(taken_by=self.other_waiter)
        report = build_staff_report(tenant=self.tenant)
        self.assertNotIn(str(self.other_waiter.id), {r["user"]["id"] for r in report["rows"] if r["user"]})
        self.assertEqual(self._by_user(report["rows"])[None]["orders"], 2)

    # --- API ---------------------------------------------------------------------

    def test_api_report_shape_and_strings(self):
        res = self._get("/api/v1/reporting/staff/", self.owner)
        self.assertEqual(res.status_code, 200, res.data)
        data = res.json()["data"]
        self.assertEqual(data["branch_scope"], "all")
        self.assertIsNone(data["branch"])
        self.assertEqual(data["currency_code"], "INR")
        self.assertEqual(data["date_from"], data["date_to"])
        by = self._by_user(data["rows"])
        cashier = by[str(self.cashier.id)]
        self.assertEqual(cashier["sales_total"], "0.00")
        self.assertEqual(cashier["avg_bill"], "0.00")
        self.assertEqual(cashier["collected"]["cash"], f"{self.inv_a1.total:.2f}")
        self.assertEqual(by[str(self.waiter.id)]["tips"], "10.00")
        self.assertIsNone(data["rows"][-1]["user"])
        self.assertEqual(
            set(data["totals"]),
            {"orders", "cancelled_orders", "bills", "sales_total", "tips", "collected", "collected_total"},
        )

        day = self._get("/api/v1/reporting/day/", self.owner).json()["data"]
        self.assertEqual(Decimal(data["totals"]["sales_total"]), Decimal(day["sales_total"]))
        self.assertEqual(
            {k: Decimal(v) for k, v in data["totals"]["collected"].items()},
            {k: Decimal(v) for k, v in day["payments_by_method"].items()},
        )

        scoped = self._get(f"/api/v1/reporting/staff/?branch={self.east.code}", self.owner)
        self.assertEqual(scoped.status_code, 200)
        self.assertEqual([r["user"]["username"] for r in scoped.json()["data"]["rows"]], ["wally"])

        today = data["date_to"]
        ranged = self._get(f"/api/v1/reporting/staff/?from={today}&to={today}", self.owner)
        self.assertEqual(ranged.status_code, 200)
        self.assertEqual(ranged.json()["data"]["totals"], data["totals"])

        for bad in ("date=nope", "branch=nope", f"from={today}&to=2000-01-01", "from=2000-01-01&to=2001-01-01"):
            with self.subTest(bad=bad):
                res = self._get(f"/api/v1/reporting/staff/?{bad}", self.owner)
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.json()["error"]["code"], "validation_error")

    def test_report_is_for_owner_and_manager_only(self):
        for user in (self.waiter, self.cashier, self.kitchen):
            with self.subTest(role=user.role):
                self.assertEqual(self._get("/api/v1/reporting/staff/", user).status_code, 403)
        # Another shop's owner can't read this shop's report.
        other_owner = User.objects.get(email=f"owner@{self.slug}2.test")
        self.assertEqual(self._get("/api/v1/reporting/staff/", other_owner).status_code, 403)

    def test_my_day(self):
        res = self._get("/api/v1/reporting/staff/me/", self.waiter)
        self.assertEqual(res.status_code, 200, res.data)
        data = res.json()["data"]
        self.assertEqual(set(data), {"date", "currency_code", "row"})
        row = data["row"]
        self.assertEqual(row["user"]["id"], str(self.waiter.id))
        self.assertEqual((row["orders"], row["cancelled_orders"], row["bills"]), (2, 1, 1))
        self.assertEqual(row["sales_total"], f"{self.inv_a1.total:.2f}")
        self.assertEqual(row["tips"], "10.00")
        self.assertEqual(row["collected_total"], "0.00")

        # All branches: wally's East sales are in his day.
        wally = self._get("/api/v1/reporting/staff/me/", self.wally).json()["data"]["row"]
        self.assertEqual(wally["user"]["username"], "wally")
        self.assertEqual(wally["collected"]["upi"], f"{self.inv_b1.total:.2f}")

        cashier = self._get("/api/v1/reporting/staff/me/", self.cashier).json()["data"]["row"]
        self.assertEqual((cashier["orders"], cashier["bills"]), (0, 0))
        self.assertEqual(cashier["collected"]["cash"], f"{self.inv_a1.total:.2f}")

        self.assertEqual(self._get("/api/v1/reporting/staff/me/", self.kitchen).status_code, 403)
        # Another shop's waiter with this shop's slug: refused.
        self.assertEqual(self._get("/api/v1/reporting/staff/me/", self.other_waiter).status_code, 403)

    def test_my_day_service_matches_report_row(self):
        report = self._by_user(build_staff_report(tenant=self.tenant)["rows"])
        for user in (self.waiter, self.wally, self.cashier, self.owner):
            with self.subTest(user=user.login_name):
                mine = build_my_day(tenant=self.tenant, user=user)["row"]
                self.assertEqual(mine, report[str(user.id)])
        nobody = build_my_day(tenant=self.tenant, user=self.kitchen)["row"]
        self.assertEqual((nobody["orders"], nobody["bills"], nobody["collected_total"]), (0, 0, ZERO))
        with self.assertRaises(ValueError):
            build_my_day(tenant=self.tenant, user=self.other_waiter)
