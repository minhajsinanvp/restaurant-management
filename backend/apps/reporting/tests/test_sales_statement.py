"""DayReport keys for the printed sales statement (reporting.md § Print sales statement,
2026-11-15): shop_name, discount_total, item_sales."""
from __future__ import annotations

from decimal import Decimal

from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.billing.models import Invoice
from apps.reporting.services import build_day_report
from apps.reporting.tests.test_better_reports import DAY, BetterReportFixture, ist

D = Decimal


class SalesStatementKeysTests(BetterReportFixture):
    def test_every_item_most_money_first_and_branch_scope(self):
        items = [self.item(f"Dish {n:02d}", f"{10 + n}.00") for n in range(1, 13)]
        self.bill(*[(it, "1") for it in items], branch=self.main, closed_at=ist(DAY, 12))
        self.bill((items[0], "3"), branch=self.east, closed_at=ist(DAY, 13))

        report = build_day_report(tenant=self.tenant, day=DAY)
        rows = report["item_sales"]
        # All 12 rows (top_items_by_revenue stops at 10), most money first.
        self.assertEqual(len(rows), 12)
        self.assertEqual(rows[0], {"name": "Dish 01", "quantity": D("4"), "revenue": D("44.00")})
        self.assertEqual(rows[1]["name"], "Dish 12")
        self.assertEqual(report["top_items_by_revenue"], rows[:10])
        self.assertEqual(report["shop_name"], "Better Rpt")

        east = build_day_report(tenant=self.tenant, day=DAY, branch=self.east)
        self.assertEqual(
            east["item_sales"], [{"name": "Dish 01", "quantity": D("3"), "revenue": D("33.00")}]
        )

    def test_discount_total_adds_bill_and_item_discounts(self):
        tea = self.item("Tea", "15.00")
        a = self.bill((tea, "4"), closed_at=ist(DAY, 9))
        b = self.bill((tea, "2"), closed_at=ist(DAY, 10))
        self.bill((tea, "2"), closed_at=ist(DAY, 11))
        # The report only sums the stored columns of closed bills.
        Invoice.objects.filter(pk=a.pk).update(discount_amount=D("5.00"))
        Invoice.objects.filter(pk=b.pk).update(line_discount_amount=D("2.50"))
        report = build_day_report(tenant=self.tenant, day=DAY)
        self.assertEqual(report["discount_total"], D("7.50"))

    def test_empty_period(self):
        report = build_day_report(tenant=self.tenant, day=DAY)
        self.assertEqual(report["item_sales"], [])
        self.assertEqual(report["discount_total"], D("0"))

    def test_day_endpoint_sends_strings(self):
        tea = self.item("Tea", "15.00")
        inv = self.bill((tea, "2"), closed_at=ist(DAY, 9))
        Invoice.objects.filter(pk=inv.pk).update(discount_amount=D("3.00"))
        token = Token.objects.create(user=self.user)
        res = APIClient().get(
            f"/api/v1/reporting/day/?from={DAY.isoformat()}&to={DAY.isoformat()}",
            HTTP_X_TENANT_SLUG=self.slug,
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 200, res.content)
        wire = res.json()["data"]
        self.assertEqual(wire["shop_name"], "Better Rpt")
        self.assertEqual(wire["discount_total"], "3.00")
        self.assertEqual(wire["item_sales"], [{"name": "Tea", "quantity": "2.000", "revenue": "30.00"}])
