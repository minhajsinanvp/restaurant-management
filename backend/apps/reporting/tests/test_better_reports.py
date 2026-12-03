"""DayReport "better reports" keys (reporting.md, 2026-10-24): avg_bill, by_hour, slow_items,
compare."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.billing.models import Invoice
from apps.billing.services import (
    add_invoice_line,
    close_invoice,
    create_invoice,
    record_payment,
)
from apps.catalog.models import MenuItem, MenuItemVariant
from apps.core.branch_services import create_branch, ensure_default_branch
from apps.core.models import PlanFeature, User
from apps.core.services import provision_trial_tenant
from apps.reporting.services import build_day_report

D = Decimal
IST = ZoneInfo("Asia/Kolkata")
DAY = date(2026, 3, 10)


def ist(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST)


class BetterReportFixture(TestCase):
    slug = "betterrpt"

    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug=self.slug,
            name="Better Rpt",
            owner_email=f"owner@{self.slug}.test",
            password="pass12345",
        )
        self.assertEqual(self.tenant.timezone, "Asia/Kolkata")
        self.user = User.objects.get(email=f"owner@{self.slug}.test")
        self.category = MenuItem.objects.for_tenant(self.tenant).get(
            slug="chicken-biryani"
        ).category
        PlanFeature.objects.update_or_create(
            plan=self.tenant.plan,
            feature_key="tenant.branches",
            defaults={"enabled": True},
        )
        self.main = ensure_default_branch(tenant=self.tenant)
        self.east = create_branch(tenant=self.tenant, code="east", name="East")

    def item(self, name: str, price: str = "100.00", *, active: bool = True) -> MenuItem:
        return MenuItem.objects.create(
            tenant=self.tenant,
            category=self.category,
            name=name,
            slug="rpt-" + name.lower().replace(" ", "-"),  # clear of the demo pack slugs
            base_price=D(price),
            is_active=active,
        )

    def bill(self, *lines, branch=None, closed_at: datetime | None = None) -> Invoice:
        """Closed, paid bill of (item, qty) lines; ``closed_at`` moved after the close."""
        inv = create_invoice(tenant=self.tenant, branch=branch or self.main)
        for item, qty in lines:
            add_invoice_line(
                tenant=self.tenant,
                invoice=inv,
                menu_item=item,
                quantity=D(qty),
                tax_rate=D("0"),
            )
        inv.refresh_from_db()
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        if closed_at is not None:
            Invoice.objects.filter(pk=inv.pk).update(closed_at=closed_at)
        inv.refresh_from_db()
        return inv


class ByDayTests(BetterReportFixture):
    """by_day (reporting.md, 2026-11-15): business days, 05:00 day end (business-day.md)."""

    def test_one_row_per_business_day_with_empty_days(self):
        tea = self.item("Tea", "15.00")
        first = self.bill((tea, "2"), closed_at=ist(DAY, 5, 0))  # first minute of DAY
        night = self.bill((tea, "3"), closed_at=ist(DAY + timedelta(days=1), 0, 30))  # still DAY
        last = self.bill((tea, "1"), closed_at=ist(DAY + timedelta(days=3), 4, 59))  # DAY+2
        self.bill((tea, "4"), closed_at=ist(DAY, 4, 59))  # the day before: outside
        self.bill((tea, "9"), closed_at=ist(DAY + timedelta(days=3), 5, 0))  # DAY+3: outside

        report = build_day_report(
            tenant=self.tenant, date_from=DAY, date_to=DAY + timedelta(days=2)
        )
        rows = report["by_day"]
        self.assertEqual(
            [r["date"] for r in rows], ["2026-03-10", "2026-03-11", "2026-03-12"]
        )
        self.assertEqual((rows[0]["bills"], rows[0]["sales"]), (2, first.total + night.total))
        self.assertEqual((rows[1]["bills"], str(rows[1]["sales"])), (0, "0.00"))
        self.assertEqual((rows[2]["bills"], rows[2]["sales"]), (1, last.total))
        self.assertEqual(sum(r["bills"] for r in rows), report["closed_invoices"])
        self.assertEqual(sum(r["sales"] for r in rows), report["sales_total"])

    def test_follows_the_shops_day_end_hour(self):
        self.tenant.day_end_hour = 0
        self.tenant.save(update_fields=["day_end_hour"])
        tea = self.item("Tea", "15.00")
        self.bill((tea, "1"), closed_at=ist(DAY + timedelta(days=1), 0, 30))
        report = build_day_report(
            tenant=self.tenant, date_from=DAY, date_to=DAY + timedelta(days=1)
        )
        self.assertEqual([r["bills"] for r in report["by_day"]], [0, 1])

    def test_single_day_and_branch_scope(self):
        tea = self.item("Tea", "15.00")
        self.bill((tea, "1"), branch=self.main, closed_at=ist(DAY, 9))
        self.bill((tea, "1"), branch=self.east, closed_at=ist(DAY, 10))
        every = build_day_report(tenant=self.tenant, day=DAY)
        east = build_day_report(tenant=self.tenant, day=DAY, branch=self.east)
        self.assertEqual(
            every["by_day"], [{"date": "2026-03-10", "bills": 2, "sales": D("30.00")}]
        )
        self.assertEqual(east["by_day"][0]["bills"], 1)


class ByHourTests(BetterReportFixture):
    def test_hours_in_shop_timezone(self):
        # business-day.md: DAY runs 05:00 .. next day 04:59; rows come 5 am → 4 am.
        tea = self.item("Tea", "15.00")
        late = self.bill((tea, "2"), closed_at=ist(DAY, 23, 30))  # 18:00 UTC same day
        early = self.bill((tea, "1"), closed_at=ist(DAY, 0, 30))  # the night before DAY
        lunch_a = self.bill((tea, "3"), closed_at=ist(DAY, 13, 15))
        lunch_b = self.bill((tea, "4"), closed_at=ist(DAY, 13, 59))
        night = self.bill((tea, "5"), closed_at=ist(DAY + timedelta(days=1), 0, 10))  # still DAY
        self.bill((tea, "6"), closed_at=ist(DAY + timedelta(days=1), 5, 0))  # next business day

        report = build_day_report(tenant=self.tenant, day=DAY)
        rows = report["by_hour"]
        self.assertEqual([r["hour"] for r in rows], [*range(5, 24), *range(0, 5)])
        by = {r["hour"]: r for r in rows}

        self.assertEqual((by[23]["bills"], by[23]["sales"]), (1, late.total))
        self.assertEqual((by[0]["bills"], by[0]["sales"]), (1, night.total))
        self.assertEqual(by[13]["bills"], 2)
        self.assertEqual(by[13]["sales"], lunch_a.total + lunch_b.total)
        # UTC hours of those bills stay empty.
        for utc_hour in (7, 8, 18, 19):
            self.assertEqual((by[utc_hour]["bills"], by[utc_hour]["sales"]), (0, D("0.00")))
        self.assertEqual(by[5]["sales"], D("0.00"))
        self.assertEqual(str(by[5]["sales"]), "0.00")

        self.assertEqual(report["closed_invoices"], 4)
        self.assertEqual(sum(r["bills"] for r in rows), report["closed_invoices"])
        self.assertEqual(sum(r["sales"] for r in rows), report["sales_total"])

        # 00:30 on DAY belongs to the night before; 05:00 the next morning starts a new day.
        before = build_day_report(tenant=self.tenant, day=DAY - timedelta(days=1))
        self.assertEqual(before["closed_invoices"], 1)
        self.assertEqual({r["hour"]: r["sales"] for r in before["by_hour"]}[0], early.total)
        next_day = build_day_report(tenant=self.tenant, day=DAY + timedelta(days=1))
        self.assertEqual(next_day["closed_invoices"], 1)
        self.assertEqual({r["hour"]: r["bills"] for r in next_day["by_hour"]}[5], 1)

    def test_empty_day_has_24_zero_rows(self):
        report = build_day_report(tenant=self.tenant, day=DAY)
        self.assertEqual(len(report["by_hour"]), 24)
        self.assertTrue(all(r["bills"] == 0 and r["sales"] == 0 for r in report["by_hour"]))

    def test_branch_scope(self):
        tea = self.item("Tea", "15.00")
        self.bill((tea, "1"), branch=self.main, closed_at=ist(DAY, 9))
        self.bill((tea, "1"), branch=self.east, closed_at=ist(DAY, 9, 30))
        main = build_day_report(tenant=self.tenant, day=DAY, branch=self.main)
        east = build_day_report(tenant=self.tenant, day=DAY, branch=self.east)
        every = build_day_report(tenant=self.tenant, day=DAY)
        hour9 = lambda r: {h["hour"]: h for h in r["by_hour"]}[9]["bills"]  # noqa: E731
        self.assertEqual(hour9(main), 1)
        self.assertEqual(hour9(east), 1)
        self.assertEqual(hour9(every), 2)


class AvgBillTests(BetterReportFixture):
    def test_average_two_places_half_up(self):
        a, b = self.item("Ten", "10.00"), self.item("Twenty", "20.00")
        bills = [
            self.bill((a, "1"), closed_at=ist(DAY, 10)),
            self.bill((a, "1"), closed_at=ist(DAY, 11)),
            self.bill((b, "1"), closed_at=ist(DAY, 12)),
        ]
        report = build_day_report(tenant=self.tenant, day=DAY)
        total = sum((i.total for i in bills), D("0"))
        self.assertEqual(report["sales_total"], total)
        expected = (total / 3).quantize(D("0.01"), rounding=ROUND_HALF_UP)
        self.assertEqual(report["avg_bill"], expected)
        self.assertEqual(report["avg_bill"], D("13.33"))  # 40 / 3
        self.assertEqual(report["avg_bill"].as_tuple().exponent, -2)

    def test_zero_bills(self):
        report = build_day_report(tenant=self.tenant, day=DAY)
        self.assertEqual(report["closed_invoices"], 0)
        self.assertEqual(report["avg_bill"], D("0.00"))
        self.assertEqual(str(report["avg_bill"]), "0.00")
        self.assertEqual(str(report["compare"]["avg_bill"]), "0.00")


class ByItemTests(BetterReportFixture):
    """by_item (reporting.md, 2026-12-03): one row per dish with its category."""

    def test_sizes_merged_categories_and_order(self):
        mandi = self.item("Mandi", "300.00")
        half = MenuItemVariant.objects.create(
            tenant=self.tenant, item=mandi, name="Half", price=D("180.00")
        )
        tea = self.item("Tea", "15.00")
        never = self.item("Never sold", "50.00")
        gone = self.item("Gone dish", "40.00")
        self.item("Gone unsold", "40.00", active=False)

        inv = create_invoice(tenant=self.tenant, branch=self.main)
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=mandi, quantity=D("2"), tax_rate=D("0"))
        add_invoice_line(
            tenant=self.tenant, invoice=inv, menu_item=mandi, variant=half, quantity=D("1"), tax_rate=D("0")
        )
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=tea, quantity=D("5"), tax_rate=D("0"))
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=gone, quantity=D("1"), tax_rate=D("0"))
        inv.refresh_from_db()
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        Invoice.objects.filter(pk=inv.pk).update(closed_at=ist(DAY, 13))
        MenuItem.objects.filter(pk=gone.pk).update(is_active=False)

        rows = {r["name"]: r for r in build_day_report(tenant=self.tenant, day=DAY)["by_item"]}
        self.assertEqual(rows["Tea"]["quantity"], D("5"))
        self.assertEqual(rows["Mandi"]["quantity"], D("3"))  # Full 2 + Half 1, one row
        self.assertEqual(rows["Mandi"]["revenue"], D("780.00"))
        self.assertEqual(rows["Mandi"]["category_id"], str(self.category.id))
        self.assertEqual(rows["Mandi"]["category_name"], self.category.name)
        self.assertEqual(rows["Never sold"]["quantity"], 0)
        self.assertTrue(rows["Never sold"]["is_active"])
        self.assertFalse(rows["Gone dish"]["is_active"])  # sold, then taken off the menu
        self.assertNotIn("Gone unsold", rows)
        names = [r["name"] for r in build_day_report(tenant=self.tenant, day=DAY)["by_item"]]
        self.assertLess(names.index("Tea"), names.index("Mandi"))  # most plates first

    def test_branch_scope(self):
        tea = self.item("Tea", "15.00")
        self.bill((tea, "2"), branch=self.east, closed_at=ist(DAY, 9))
        main = build_day_report(tenant=self.tenant, day=DAY, branch=self.main)
        tea_row = next(r for r in main["by_item"] if r["name"] == "Tea")
        self.assertEqual(tea_row["quantity"], 0)


class SlowItemsTests(BetterReportFixture):
    def setUp(self):
        super().setUp()
        # Start from an empty menu so the expected rows are exact.
        MenuItem.objects.for_tenant(self.tenant).update(is_active=False)
        self.appam = self.item("Appam", "40.00")
        self.beef = self.item("Beef Fry", "180.00")
        self.chai = self.item("Chai", "15.00")
        self.dosa = self.item("Dosa", "60.00")
        self.old = self.item("Old Item", "10.00", active=False)

    def names(self, rows):
        return [r["name"] for r in rows]

    def test_fewest_first_with_never_sold_and_branch_scope(self):
        self.bill((self.beef, "2"), (self.dosa, "3"), branch=self.main, closed_at=ist(DAY, 13))
        self.bill((self.chai, "1"), (self.dosa, "1"), branch=self.east, closed_at=ist(DAY, 20))
        # Outside the range: Appam stays at 0 sold.
        self.bill((self.appam, "9"), branch=self.main, closed_at=ist(DAY - timedelta(days=1), 12))

        every = build_day_report(tenant=self.tenant, day=DAY)
        rows = every["slow_items"]
        self.assertEqual(self.names(rows), ["Appam", "Chai", "Beef Fry", "Dosa"])
        self.assertNotIn(str(self.old.id), [r["menu_item_id"] for r in rows])
        by = {r["name"]: r for r in rows}
        self.assertEqual(by["Appam"]["menu_item_id"], str(self.appam.id))
        self.assertEqual((by["Appam"]["quantity"], by["Appam"]["revenue"]), (D("0"), D("0.00")))
        self.assertEqual(str(by["Appam"]["revenue"]), "0.00")
        self.assertEqual((by["Dosa"]["quantity"], by["Dosa"]["revenue"]), (D("4"), D("240.00")))
        self.assertEqual((by["Beef Fry"]["quantity"], by["Beef Fry"]["revenue"]), (D("2"), D("360.00")))

        main = build_day_report(tenant=self.tenant, day=DAY, branch=self.main)
        self.assertEqual(self.names(main["slow_items"]), ["Appam", "Chai", "Beef Fry", "Dosa"])
        self.assertEqual(
            [r["quantity"] for r in main["slow_items"]], [D("0"), D("0"), D("2"), D("3")]
        )

        east = build_day_report(tenant=self.tenant, day=DAY, branch=self.east)
        # Active items are shop-wide; only the sold counts follow the branch.
        self.assertEqual(self.names(east["slow_items"]), ["Appam", "Beef Fry", "Chai", "Dosa"])
        self.assertEqual(
            [r["quantity"] for r in east["slow_items"]], [D("0"), D("0"), D("1"), D("1")]
        )

    def test_item_turned_inactive_after_selling_is_left_out(self):
        self.bill((self.chai, "1"), closed_at=ist(DAY, 9))
        MenuItem.objects.filter(pk=self.chai.pk).update(is_active=False)
        report = build_day_report(tenant=self.tenant, day=DAY)
        self.assertEqual(self.names(report["slow_items"]), ["Appam", "Beef Fry", "Dosa"])

    def test_at_most_ten_rows(self):
        extra = [self.item(f"Item {n:02d}", "5.00") for n in range(1, 13)]
        self.bill((extra[0], "1"), closed_at=ist(DAY, 9))
        rows = build_day_report(tenant=self.tenant, day=DAY)["slow_items"]
        self.assertEqual(len(rows), 10)
        # 15 never-sold items: the first ten by name.
        self.assertEqual(
            self.names(rows),
            ["Appam", "Beef Fry", "Chai", "Dosa", *[f"Item {n:02d}" for n in range(2, 8)]],
        )

    def test_other_tenant_items_and_sales_stay_out(self):
        other = provision_trial_tenant(
            slug="otherrpt",
            name="Other Rpt",
            owner_email="owner@otherrpt.test",
            password="pass12345",
        )
        other_biryani = MenuItem.objects.for_tenant(other).get(slug="chicken-biryani")
        inv = create_invoice(tenant=other)
        add_invoice_line(tenant=other, invoice=inv, menu_item=other_biryani, quantity=D("1"))
        inv.refresh_from_db()
        record_payment(tenant=other, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=other, invoice=inv)
        Invoice.objects.filter(pk=inv.pk).update(closed_at=ist(DAY, 12))

        report = build_day_report(tenant=self.tenant, day=DAY)
        other_ids = {
            str(pk) for pk in MenuItem.objects.for_tenant(other).values_list("id", flat=True)
        }
        self.assertFalse(other_ids & {r["menu_item_id"] for r in report["slow_items"]})
        self.assertEqual(self.names(report["slow_items"]), ["Appam", "Beef Fry", "Chai", "Dosa"])
        self.assertEqual(sum(r["bills"] for r in report["by_hour"]), 0)
        self.assertEqual(report["compare"]["closed_invoices"], 0)


class CompareTests(BetterReportFixture):
    def setUp(self):
        super().setUp()
        self.tea = self.item("Tea", "15.00")
        self.today = self.bill((self.tea, "1"), closed_at=ist(DAY, 12))
        self.minus1 = self.bill((self.tea, "2"), closed_at=ist(DAY - timedelta(days=1), 12))
        self.minus7 = self.bill((self.tea, "3"), closed_at=ist(DAY - timedelta(days=7), 12))
        # First minutes of the 7-day compare window (business day starts 05:00, business-day.md).
        self.minus13 = self.bill((self.tea, "4"), closed_at=ist(DAY - timedelta(days=13), 5, 15))
        # Last minutes before that window (04:45 = still the night of DAY-14): outside both.
        self.bill((self.tea, "5"), closed_at=ist(DAY - timedelta(days=13), 4, 45))
        # Other branch, the day before: only in the all-shops compare.
        self.east_minus1 = self.bill(
            (self.tea, "6"), branch=self.east, closed_at=ist(DAY - timedelta(days=1), 18)
        )

    def test_one_day_compares_with_the_day_before(self):
        report = build_day_report(tenant=self.tenant, day=DAY)
        cmp = report["compare"]
        prev = DAY - timedelta(days=1)
        self.assertEqual((cmp["date_from"], cmp["date_to"]), (prev.isoformat(), prev.isoformat()))
        self.assertEqual(cmp["closed_invoices"], 2)
        total = self.minus1.total + self.east_minus1.total
        self.assertEqual(cmp["sales_total"], total)
        self.assertEqual(cmp["avg_bill"], (total / 2).quantize(D("0.01"), rounding=ROUND_HALF_UP))

        main = build_day_report(tenant=self.tenant, day=DAY, branch=self.main)["compare"]
        self.assertEqual(main["closed_invoices"], 1)
        self.assertEqual(main["sales_total"], self.minus1.total)
        self.assertEqual(main["avg_bill"], self.minus1.total)

    def test_seven_days_compare_with_the_seven_before(self):
        start = DAY - timedelta(days=6)
        report = build_day_report(tenant=self.tenant, date_from=start, date_to=DAY, branch=self.main)
        self.assertEqual(report["closed_invoices"], 2)  # today + day before
        cmp = report["compare"]
        self.assertEqual(cmp["date_from"], (DAY - timedelta(days=13)).isoformat())
        self.assertEqual(cmp["date_to"], (DAY - timedelta(days=7)).isoformat())
        self.assertEqual(cmp["closed_invoices"], 2)
        self.assertEqual(cmp["sales_total"], self.minus7.total + self.minus13.total)

    def test_compare_window_does_not_overlap_the_range(self):
        report = build_day_report(
            tenant=self.tenant, date_from=DAY - timedelta(days=1), date_to=DAY
        )
        cmp = report["compare"]
        self.assertEqual(cmp["date_from"], (DAY - timedelta(days=3)).isoformat())
        self.assertEqual(cmp["date_to"], (DAY - timedelta(days=2)).isoformat())
        self.assertEqual(cmp["closed_invoices"], 0)
        self.assertEqual(cmp["sales_total"], D("0.00"))


class FixedQueriesAndApiTests(BetterReportFixture):
    def count_queries(self, **kwargs) -> int:
        with CaptureQueriesContext(connection) as ctx:
            build_day_report(tenant=self.tenant, day=DAY, **kwargs)
        return len(ctx.captured_queries)

    def test_fixed_number_of_queries(self):
        tea = self.item("Tea", "15.00")
        build_day_report(tenant=self.tenant, day=DAY)  # warm-up
        self.bill((tea, "1"), closed_at=ist(DAY, 9))
        small_all = self.count_queries()
        small_main = self.count_queries(branch=self.main)

        for n in range(8):
            extra = self.item(f"Extra {n}", "20.00")
            self.bill(
                (tea, "1"),
                (extra, "2"),
                branch=self.east if n % 2 else self.main,
                closed_at=ist(DAY, 6 + 2 * n, 10),  # inside the 05:00 business day
            )
        self.bill((tea, "1"), closed_at=ist(DAY - timedelta(days=1), 12))  # compare row

        self.assertEqual(self.count_queries(), small_all)
        self.assertEqual(self.count_queries(branch=self.main), small_main)
        self.assertEqual(build_day_report(tenant=self.tenant, day=DAY)["closed_invoices"], 9)

    def test_day_endpoint_carries_new_keys(self):
        tea = self.item("Tea", "15.00")
        self.bill((tea, "2"), closed_at=ist(DAY, 9))
        token = Token.objects.create(user=self.user)
        res = APIClient().get(
            f"/api/v1/reporting/day/?date={DAY.isoformat()}",
            HTTP_X_TENANT_SLUG=self.slug,
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 200, res.content)
        data = res.data["data"]
        for key in ("avg_bill", "by_hour", "slow_items", "compare"):
            self.assertIn(key, data)
        self.assertEqual(len(data["by_hour"]), 24)
        self.assertEqual({r["hour"]: r["bills"] for r in data["by_hour"]}[9], 1)
        self.assertEqual(
            set(data["compare"]),
            {"date_from", "date_to", "closed_invoices", "sales_total", "avg_bill"},
        )
        # Existing keys unchanged.
        self.assertEqual(data["closed_invoices"], 1)
        self.assertIsInstance(data["sales_total"], str)
        # On the wire the new money / quantities are strings, like every other money key.
        wire = res.json()["data"]
        self.assertIsInstance(wire["avg_bill"], str)
        self.assertIsInstance(wire["by_hour"][9]["sales"], str)
        self.assertIsInstance(wire["compare"]["sales_total"], str)
        self.assertIsInstance(wire["compare"]["avg_bill"], str)
        self.assertTrue(all(isinstance(r["quantity"], str) for r in wire["slow_items"]))
