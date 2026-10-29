"""DayReport keys for the Reports fact cards (reporting.md, 2026-10-30): top_items_by_revenue,
items_sold, unsold_items_count."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.catalog.models import MenuItem
from apps.reporting.services import build_day_report
from apps.reporting.tests.test_better_reports import DAY, BetterReportFixture, ist

D = Decimal


class ReportCardKeysTests(BetterReportFixture):
    def setUp(self):
        super().setUp()
        # Start from an empty menu so the counts are exact.
        MenuItem.objects.for_tenant(self.tenant).update(is_active=False)
        self.madhooth = self.item("Madhooth", "640.00")
        self.lime = self.item("Lime juice", "25.00")
        self.water = self.item("Water", "20.00")
        self.pepsi = self.item("Pepsi", "40.00")
        self.khubus = self.item("Khubus", "10.00")

    def test_by_money_plates_and_unsold_count(self):
        self.bill((self.madhooth, "2"), (self.lime, "5"), branch=self.main, closed_at=ist(DAY, 13))
        self.bill((self.water, "4"), branch=self.east, closed_at=ist(DAY, 20))
        # The day before: never part of the counts.
        self.bill((self.pepsi, "3"), closed_at=ist(DAY - timedelta(days=1), 12))

        report = build_day_report(tenant=self.tenant, day=DAY)
        # Plates first: Lime juice (5) leads; by money: Madhooth (₹1,280) leads.
        self.assertEqual([r["name"] for r in report["top_items"]], ["Lime juice", "Water", "Madhooth"])
        self.assertEqual(
            [(r["name"], r["revenue"]) for r in report["top_items_by_revenue"]],
            [("Madhooth", D("1280.00")), ("Lime juice", D("125.00")), ("Water", D("80.00"))],
        )
        self.assertEqual(report["items_sold"], {"quantity": D("11"), "revenue": D("1485.00")})
        self.assertEqual(report["unsold_items_count"], 2)  # Pepsi (sold the day before), Khubus

        main = build_day_report(tenant=self.tenant, day=DAY, branch=self.main)
        self.assertEqual([r["name"] for r in main["top_items_by_revenue"]], ["Madhooth", "Lime juice"])
        self.assertEqual(main["items_sold"], {"quantity": D("7"), "revenue": D("1405.00")})
        self.assertEqual(main["unsold_items_count"], 3)  # Water sold only at East

    def test_money_ties_go_to_more_plates_then_name(self):
        twenty = self.item("Cutlet", "20.00")
        forty = self.item("Bonda", "40.00")
        self.bill((twenty, "2"), (forty, "1"), (self.water, "2"), closed_at=ist(DAY, 10))
        rows = build_day_report(tenant=self.tenant, day=DAY)["top_items_by_revenue"]
        self.assertEqual([r["name"] for r in rows], ["Cutlet", "Water", "Bonda"])

    def test_top_ten_and_full_unsold_count(self):
        extra = [self.item(f"Item {n:02d}", f"{10 + n}.00") for n in range(1, 13)]
        self.bill(*[(it, "1") for it in extra], closed_at=ist(DAY, 9))
        report = build_day_report(tenant=self.tenant, day=DAY)
        rows = report["top_items_by_revenue"]
        self.assertEqual(len(rows), 10)
        self.assertEqual(rows[0]["name"], "Item 12")
        self.assertEqual(report["items_sold"]["quantity"], D("12"))
        # 5 never sold: all counted, though slow_items shows 10 rows at most.
        self.assertEqual(report["unsold_items_count"], 5)
        self.assertEqual(len(report["slow_items"]), 10)

    def test_empty_period(self):
        report = build_day_report(tenant=self.tenant, day=DAY)
        self.assertEqual(report["top_items_by_revenue"], [])
        self.assertEqual(report["items_sold"], {"quantity": D("0"), "revenue": D("0")})
        self.assertEqual(str(report["items_sold"]["revenue"]), "0.00")
        self.assertEqual(report["unsold_items_count"], 5)

    def test_day_endpoint_sends_strings(self):
        self.bill((self.madhooth, "1"), (self.lime, "2"), closed_at=ist(DAY, 9))
        token = Token.objects.create(user=self.user)
        res = APIClient().get(
            f"/api/v1/reporting/day/?date={DAY.isoformat()}",
            HTTP_X_TENANT_SLUG=self.slug,
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 200, res.content)
        wire = res.json()["data"]
        self.assertEqual(
            wire["top_items_by_revenue"][0],
            {"name": "Madhooth", "quantity": "1.000", "revenue": "640.00"},
        )
        self.assertEqual(wire["items_sold"], {"quantity": "3.000", "revenue": "690.00"})
        self.assertEqual(wire["unsold_items_count"], 3)
