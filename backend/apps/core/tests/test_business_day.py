"""Business day (business-day.md, 2026-11-15): a shop's day runs from ``Tenant.day_end_hour``
(default 05:00) to the same hour next morning, in Reports, Bills, Expenses, Top sellers and Day
close alike."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.billing.models import Invoice
from apps.billing.selectors import top_sold_menu_items
from apps.billing.services import add_invoice_line, close_invoice, create_invoice, record_payment
from apps.catalog.models import MenuItem
from apps.core import business_day
from apps.core.branch_services import ensure_default_branch
from apps.core.models import Tenant, User
from apps.core.services import provision_trial_tenant
from apps.reporting.services import build_day_report

D = Decimal
IST = ZoneInfo("Asia/Kolkata")
NIGHT = date(2026, 11, 13)  # Friday night; 14 Nov 00:30 still belongs to it


def ist(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST)


class HelperTests(TestCase):
    def setUp(self):
        self.tenant = Tenant(slug="bd", name="BD", timezone="Asia/Kolkata", day_end_hour=5)

    def test_default_is_five(self):
        self.assertEqual(Tenant._meta.get_field("day_end_hour").default, 5)
        self.assertEqual(business_day.day_end_hour(Tenant(slug="x", name="x")), 5)

    def test_after_midnight_is_the_night_before(self):
        f = business_day.business_date_for
        self.assertEqual(f(self.tenant, ist(NIGHT, 22)), NIGHT)
        self.assertEqual(f(self.tenant, ist(NIGHT + timedelta(days=1), 0, 30)), NIGHT)
        self.assertEqual(f(self.tenant, ist(NIGHT + timedelta(days=1), 4, 59)), NIGHT)
        self.assertEqual(f(self.tenant, ist(NIGHT + timedelta(days=1), 5)), NIGHT + timedelta(days=1))

    def test_bounds_and_window(self):
        start, end = business_day.day_bounds(self.tenant, NIGHT)
        self.assertEqual(start, ist(NIGHT, 5))
        self.assertEqual(end, ist(NIGHT + timedelta(days=1), 5) - timedelta(microseconds=1))
        start, end = business_day.day_window(self.tenant, NIGHT, NIGHT + timedelta(days=1))
        self.assertEqual((start, end), (ist(NIGHT, 5), ist(NIGHT + timedelta(days=2), 5)))

    def test_midnight_shop(self):
        self.tenant.day_end_hour = 0
        self.assertEqual(
            business_day.business_date_for(self.tenant, ist(NIGHT + timedelta(days=1), 0, 30)),
            NIGHT + timedelta(days=1),
        )
        self.assertEqual(business_day.hour_order(self.tenant), list(range(24)))

    def test_hour_order_starts_at_day_end(self):
        order = business_day.hour_order(self.tenant)
        self.assertEqual(order[:2], [5, 6])
        self.assertEqual(order[-5:], [0, 1, 2, 3, 4])
        self.assertEqual(sorted(order), list(range(24)))

    def test_bad_stored_value_falls_back(self):
        self.tenant.day_end_hour = 23
        self.assertEqual(business_day.day_end_hour(self.tenant), 5)


class ShopFixture(TestCase):
    slug = "bdshop"

    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug=self.slug, name="Night Shop", owner_email=f"owner@{self.slug}.test",
            password="pass12345",
        )
        self.owner = User.objects.get(email=f"owner@{self.slug}.test")
        self.branch = ensure_default_branch(tenant=self.tenant)
        self.category = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani").category
        self.item = MenuItem.objects.create(
            tenant=self.tenant, category=self.category, name="Shawarma", slug="bd-shawarma",
            base_price=D("100.00"),
        )
        self.client = APIClient()
        token, _ = Token.objects.get_or_create(user=self.owner)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {token.key}", HTTP_X_TENANT_SLUG=self.slug
        )

    def bill(self, closed_at: datetime, qty: str = "1") -> Invoice:
        inv = create_invoice(tenant=self.tenant, branch=self.branch)
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.item,
                         quantity=D(qty), tax_rate=D("0"))
        inv.refresh_from_db()
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        Invoice.objects.filter(pk=inv.pk).update(closed_at=closed_at, created_at=closed_at)
        inv.payments.update(recorded_at=closed_at)
        inv.refresh_from_db()
        return inv


class ReportTests(ShopFixture):
    def test_half_past_midnight_bill_is_on_the_night_it_was_made(self):
        self.bill(ist(NIGHT, 21))
        self.bill(ist(NIGHT + timedelta(days=1), 0, 30))
        self.bill(ist(NIGHT + timedelta(days=1), 4, 59))
        self.bill(ist(NIGHT + timedelta(days=1), 5, 0))  # next business day
        night = build_day_report(tenant=self.tenant, day=NIGHT)
        self.assertEqual(night["closed_invoices"], 3)
        self.assertEqual(night["payments_by_method"]["cash"], D("300.00"))
        nxt = build_day_report(tenant=self.tenant, day=NIGHT + timedelta(days=1))
        self.assertEqual(nxt["closed_invoices"], 1)

    def test_sales_by_hour_runs_five_am_to_four_am(self):
        self.bill(ist(NIGHT, 21))
        self.bill(ist(NIGHT + timedelta(days=1), 0, 30))
        rows = build_day_report(tenant=self.tenant, day=NIGHT)["by_hour"]
        self.assertEqual([r["hour"] for r in rows][:1] + [r["hour"] for r in rows][-1:], [5, 4])
        by = {r["hour"]: r["bills"] for r in rows}
        self.assertEqual((by[21], by[0]), (1, 1))

    def test_midnight_setting_keeps_the_old_calendar_day(self):
        Tenant.objects.filter(pk=self.tenant.pk).update(day_end_hour=0)
        self.tenant.refresh_from_db()
        self.bill(ist(NIGHT + timedelta(days=1), 0, 30))
        self.assertEqual(build_day_report(tenant=self.tenant, day=NIGHT)["closed_invoices"], 0)

    def test_today_at_one_am_is_last_night(self):
        self.bill(ist(NIGHT, 22))
        with mock.patch("django.utils.timezone.now", return_value=ist(NIGHT + timedelta(days=1), 1)):
            report = build_day_report(tenant=self.tenant)
        self.assertEqual(report["closed_invoices"], 1)

    def test_bills_list_filter_uses_business_day(self):
        late = self.bill(ist(NIGHT + timedelta(days=1), 0, 30))
        res = self.client.get(f"/api/v1/billing/invoices/?from={NIGHT}&to={NIGHT}")
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        rows = data["results"] if isinstance(data, dict) else data
        self.assertIn(str(late.id), [r["id"] for r in rows])

    def test_top_sellers_count_last_night_until_five(self):
        self.bill(ist(NIGHT + timedelta(days=1), 0, 30), qty="3")
        with mock.patch("django.utils.timezone.now", return_value=ist(NIGHT + timedelta(days=1), 2)):
            rows = top_sold_menu_items(self.tenant, days=1, branch=None)
        self.assertEqual([(r["menu_item_id"], r["quantity"]) for r in rows][:1],
                         [(self.item.id, D("3.000"))])


class SettingTests(ShopFixture):
    def test_get_and_patch_shop_settings(self):
        res = self.client.get("/api/v1/tenant/settings/")
        self.assertEqual(res.json()["data"]["day_end_hour"], 5)
        res = self.client.patch("/api/v1/tenant/settings/", {"day_end_hour": 3}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["data"]["day_end_hour"], 3)
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.day_end_hour, 3)

    def test_patch_rejects_out_of_range(self):
        for bad in (9, -1, True, "five", 4.5):
            res = self.client.patch("/api/v1/tenant/settings/", {"day_end_hour": bad}, format="json")
            self.assertEqual(res.status_code, 400, bad)
            self.assertIn("day_end_hour", res.json()["error"]["details"])

    def test_tenant_me_carries_it(self):
        res = self.client.get("/api/v1/tenant/me/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["data"]["day_end_hour"], 5)

    def test_superadmin_can_set_it(self):
        from apps.core.services import ensure_platform_tenant

        admin = User.objects.create_superuser(
            email="root@bd.test", password="ops-pass-12345", tenant=ensure_platform_tenant(),
            login_name="opsbd",
        )
        ops = APIClient()
        ops.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=admin).key}")
        url = f"/api/v1/ops/tenants/{self.tenant.id}/pos-screen/"
        res = ops.patch(url, {"day_end_hour": 4}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["data"]["day_end_hour"], 4)
        res = ops.patch(url, {"day_end_hour": 12}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_day_close_uses_the_shop_hour(self):
        from apps.cashdesk.services import business_date_for

        Tenant.objects.filter(pk=self.tenant.pk).update(day_end_hour=2)
        self.tenant.refresh_from_db()
        self.assertEqual(business_date_for(self.tenant, ist(NIGHT + timedelta(days=1), 1)), NIGHT)
        self.assertEqual(
            business_date_for(self.tenant, ist(NIGHT + timedelta(days=1), 3)),
            NIGHT + timedelta(days=1),
        )
